"""Generate page, price, reference upload, job status, costs and balance."""

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from ..db import Database
from ..errors import UserError
from ..fileops import place_without_overwrite
from ..gallery import SORTS
from ..jobs import ACTIVE, FINAL, FormAlreadySent, JobRequest, JobService, partly_failed
from ..library import chosen_folders, filter_library, library_folders, library_lists
from ..models import GenerationSpec, get_adapter
from ..models import catalog
from ..models.catalog import DEFAULT_MODEL, Choice, model_by_key, model_key_for, resolve_choice
from ..models.sizes import aspects, find_size, pick_tier, tiers
from ..paging import PAGE_SIZES, chosen_size, page_of, page_size
from ..projects import NotFound, project_dir
from ..reapi.mcp import McpError
from .deps import TEMPLATES, age_parts, current_language, decimal, json_error, render, wants_json
from .gallery_actions import file_system_error
from .pages import not_found, project_or_404
from .uploads import length_refusal, stage_uploads, upload_stem

router = APIRouter()

DEFAULTS = {
    "provider": "openai",
    "model": DEFAULT_MODEL,
    "channel": "standard",
    "aspect": "16:9",
    "tier": "Full HD",
    "count": "1",
}
FIELDS = (*DEFAULTS, "prompt", "client_token", "estimated_credits")
BALANCE_CACHE = timedelta(seconds=60)
JOB_HISTORY_LIMIT = 200
COST_DAYS = 30


def run_in_worker(app, func, *args) -> None:
    """Run job work in a worker thread; the app waits for these briefly on shutdown."""
    future = asyncio.ensure_future(asyncio.to_thread(func, *args))
    app.state.workers.add(future)
    future.add_done_callback(app.state.workers.discard)


def start_job(app, job_id: str) -> None:
    run_in_worker(app, app.state.jobs.run_job, job_id)


def create_job_with_key(app, req: JobRequest, client_token: str) -> str | None:
    """The job id; None, and no job stored, when there is no reAPI key."""
    # The lock that web/settings_page.py _save_and_apply holds: removing the key either sees this job as
    # running or happens before it, never in between.
    with app.state.reapi_lock:
        if app.state.jobs.client is None:
            return None
        return app.state.jobs.create_job(req, client_token)


async def read_generation_form(request: Request) -> tuple[dict[str, str], list[str]]:
    """All single form fields (the model's settings vary), the prompt unstripped, and the references in order."""
    data = await request.form()
    values = dict.fromkeys(FIELDS, "")
    values.update({name: str(value).strip() for name, value in data.items() if name != "references"})
    # A form sends line breaks as CR LF; the browser counts them as one character, and so does the limit.
    values["prompt"] = str(data.get("prompt", "")).replace("\r\n", "\n")
    return values, [str(ref) for ref in data.getlist("references")]


def shown_choice(values: dict[str, str]) -> Choice:
    """The valid choice closest to the form values; puts it and valid setting values back into values.

    Used to show the form and to price a draft with stale values; never when sending.
    """
    choice = resolve_choice(values.get("provider", ""), values.get("model", ""), values.get("channel", ""))
    values.update(provider=choice.provider.key, model=choice.model.key, channel=choice.channel)
    for setting in choice.capabilities.settings:
        if values.get(setting.name) not in setting.values:
            values[setting.name] = setting.default
    return choice


def job_request(project: str, values: dict[str, str], references: list[str]) -> JobRequest:
    """The job exactly as the form names it; an unknown model or channel is refused, not replaced."""
    try:
        count = int(values["count"] or 1)
    except ValueError as exc:
        raise UserError("count must be a number", "error.count_number") from exc
    model = model_by_key(values["model"])
    adapter = get_adapter(model.family)
    try:
        adapter.model_id(model.variant, values["channel"])
    except ValueError as exc:
        raise UserError(f"unknown channel: {values['channel']}", "error.model") from exc
    settings = adapter.capabilities(model.variant, values["channel"]).settings
    estimate = values.get("estimated_credits", "")
    return JobRequest(
        project=project,
        family=model.family,
        variant=model.variant,
        channel=values["channel"],
        prompt=values["prompt"],
        references=references,
        aspect=values["aspect"],
        tier=values["tier"],
        # Only this model's settings; fields of other models in the form are ignored.
        options={setting.name: values[setting.name] for setting in settings if values.get(setting.name)},
        count=count,
        estimated_credits=decimal(estimate, 9),
    )


def model_fields_context(values: dict[str, str]) -> dict[str, Any]:
    """What _model_row.html and _image_row.html need; corrects values to a valid choice, size and count."""
    choice = shown_choice(values)
    try:
        values["tier"] = pick_tier(values["aspect"], values["tier"])
    except UserError:
        values["aspect"], values["tier"] = DEFAULTS["aspect"], DEFAULTS["tier"]
    count = decimal(values["count"], 3) or 1
    values["count"] = str(min(max(count, 1), choice.capabilities.max_count))
    return {
        "choice": choice,
        "providers": catalog.PROVIDERS,
        "values": values,
        "aspects": aspects(),
        "tiers": tiers(values["aspect"]),
    }


LIBRARY_VIEWS = ("refs", "recent")  # first = default


def library_context(request: Request, name: str, project: Path, view: str, folder: str, query: str,
                    number: object) -> dict[str, Any]:
    """What _library.html needs for one page of one view; unknown values fall back to the first."""
    settings = request.app.state.settings
    db = request.app.state.db
    sort = db.get_setting("ui.library_sort")
    sort = sort if sort in SORTS else SORTS[0]
    view = view if view in LIBRARY_VIEWS else LIBRARY_VIEWS[0]
    refs, recent = library_lists(settings, project, sort, folders=chosen_folders(db))
    folders = library_folders(refs)
    folder = folder if folder in dict(folders) else ""
    found = filter_library(refs if view == "refs" else recent, folder, query)
    page = page_of(len(found), number, page_size(db.get_setting("ui.page_size")))
    return {
        "library_view": view,
        "library_images": found[page.start:page.end],
        "library_counts": {"refs": len(refs), "recent": len(recent)},
        "library_folders": folders,
        "library_folder": folder,
        "library_query": query,
        "library_sort": sort,
        "sorts": SORTS,
        "library_page": page,
        "page_sizes": PAGE_SIZES,
    }


def generate_page(
    request: Request,
    name: str,
    status_code: int = 200,
    values: dict[str, str] | None = None,
    references: list[str] | None = None,
    error: str | None = None,
    error_key: str | None = None,
    error_params: dict[str, object] | None = None,
    from_job: str | None = None,
    missing_from_job: list[str] | None = None,
) -> HTMLResponse:
    project = project_or_404(request, name)
    if values is None:
        last = request.app.state.db.get_setting("ui.last_generation") or {}
        # Keys the form does not know (e.g. "variant") are ignored; without "model" DEFAULT_MODEL opens.
        values = DEFAULTS | {str(key): str(value) for key, value in last.items()}
        values["prompt"] = ""
    fields = model_fields_context(dict(values))
    return render(
        request,
        "generate.html",
        status_code=status_code,
        project=name,
        client_token=uuid.uuid4().hex,
        selected_references=references or [],
        **library_context(request, name, project, "refs", "", "", 1),
        references_folder=request.app.state.settings.folder_references,
        max_references=fields["choice"].capabilities.max_references,
        can_generate=request.app.state.jobs.client is not None,
        **fields,
        error=error,
        error_key=error_key,
        error_params=error_params or {},
        from_job=from_job,
        missing_from_job=missing_from_job or [],
    )


def values_from_job(job: dict[str, Any]) -> dict[str, str]:
    """Form values of a stored job; a model the catalog does not have is left empty and resolves to the default."""
    provider, model = model_key_for(job["family"], job["variant"]) or ("", "")
    values = DEFAULTS | {"provider": provider, "model": model, "channel": job["channel"], "aspect": job["aspect"],
                         "tier": job["tier"], "count": str(job["count"])}
    values.update({str(key): str(value) for key, value in job["options"].items()})
    values["prompt"] = job["prompt"]
    return values


@router.get("/projects/{name}/generate", response_class=HTMLResponse)
def generate_form(request: Request, name: str, from_job: str | None = Query(None, alias="from")) -> HTMLResponse:
    if from_job is None:
        return generate_page(request, name)
    project = project_or_404(request, name)
    job = request.app.state.jobs.get_job(from_job)
    if job is None or job["project"] != name:
        raise not_found()
    present, missing = [], []
    for path in job["references"]:
        try:
            JobService._reference_file(project, path)
            present.append(path)
        except UserError:
            missing.append(path)
    return generate_page(request, name, values=values_from_job(job), references=present, from_job=from_job,
                         missing_from_job=missing)


@router.get("/projects/{name}/library", response_class=HTMLResponse)
def library_part(request: Request, name: str, view: str = "", folder: str = "", q: str = "", sort: str = "",
                 page: str = "1", size: str = "") -> HTMLResponse:
    """The library alone, for generate.js, which also writes the limit note; a valid sort or size is kept."""
    project = project_or_404(request, name)
    db = request.app.state.db
    if sort in SORTS:
        db.keep_setting("ui.library_sort", sort)
    if (chosen := chosen_size(size)) is not None:
        db.keep_setting("ui.page_size", chosen)
    return render(request, "_library.html", project=name, selected_references=[],
                  references_folder=request.app.state.settings.folder_references,
                  **library_context(request, name, project, view, folder, q, page))


@router.get("/projects/{name}/last-job", response_class=HTMLResponse)
def last_job(request: Request, name: str) -> HTMLResponse:
    """Status line of the project's newest job; empty without one."""
    project_or_404(request, name)
    with request.app.state.db.connect() as conn:
        job = conn.execute(
            """SELECT id, status, created_at,
                      (SELECT COUNT(*) FROM results WHERE job_id = jobs.id AND status = 'inbox') AS inbox
               FROM jobs WHERE project = ? ORDER BY created_at DESC LIMIT 1""",
            (name,),
        ).fetchone()
    if job is None:
        return HTMLResponse("")
    age_key, age_number = age_parts(request.app.state.clock(), datetime.fromisoformat(job["created_at"]))
    return render(request, "_last_job.html", project=name, job=dict(job), running=job["status"] in ACTIVE,
                  age_key=age_key, age_number=age_number)


@router.get("/projects/{name}/model-fields", response_class=HTMLResponse)
def model_fields(request: Request, name: str) -> HTMLResponse:
    """Both chip rows for another provider, model, channel or aspect ratio; the image row replaces its own by id."""
    project_or_404(request, name)
    values = DEFAULTS | dict(request.query_params)
    values.pop("prompt", None)
    row = render(request, "_model_row.html", project=name, can_generate=request.app.state.jobs.client is not None,
                 **model_fields_context(values))
    image_row = TEMPLATES.get_template("_image_row.html").render(row.context | {"oob": True})
    return HTMLResponse(row.body.decode() + image_row)


@router.post("/projects/{name}/estimate", response_class=HTMLResponse)
async def estimate(request: Request, name: str) -> HTMLResponse:
    project_or_404(request, name)
    values, references = await read_generation_form(request)
    credits = None
    size = None
    mcp = request.app.state.mcp
    if mcp is not None:
        values["prompt"] = values["prompt"].strip() or "-"  # the price does not depend on the text
        try:
            # A draft can carry a size tier that the chosen aspect ratio does not offer.
            values["tier"] = pick_tier(values["aspect"], values["tier"])
        except UserError:
            pass
        base = request.app.state.settings.public_base_url
        urls = tuple(f"{base}/webtemp/estimate/ref-{i:02d}.png" for i in range(1, len(references) + 1))
        shown_choice(values)  # a draft can carry a model or setting values the catalog does not offer
        try:
            req = job_request(name, values, references)
            adapter = get_adapter(req.family)
            spec = GenerationSpec(family=req.family, variant=req.variant, channel=req.channel, prompt=req.prompt,
                                  reference_urls=urls, target=find_size(req.aspect, req.tier), options=req.options,
                                  count=req.count)
            prices = []
            for payload in adapter.build_payloads(spec):
                model = payload.pop("model")
                prices.append(await run_in_threadpool(mcp.estimate_cost, model, payload))
            credits = None if any(price is None for price in prices) else sum(prices)
            size = (req.count, spec.target.width, spec.target.height)
        except (ValueError, McpError):
            credits = None
    return render(request, "_price.html", credits=credits, size=size)


@router.post("/projects/{name}/generate", response_model=None)
async def submit_generation(request: Request, name: str) -> Response:
    project_or_404(request, name)
    jobs = request.app.state.jobs
    if jobs.client is None:
        raise HTTPException(status_code=503, detail="no reAPI key is set")
    values, references = await read_generation_form(request)
    try:
        if not values["client_token"]:
            raise UserError("the form is incomplete; reload the page", "error.form_incomplete")
        req = job_request(name, values, references)
        job_id = await run_in_threadpool(create_job_with_key, request.app, req, values["client_token"])
    except FormAlreadySent:
        return generate_page(request, name, 409, values=values, references=references, error_key="generate.already_sent")
    except UserError as exc:
        return generate_page(request, name, 400, values=values, references=references, error_key=exc.key,
                             error_params=exc.params)
    except ValueError as exc:
        return generate_page(request, name, 400, values=values, references=references, error=str(exc))
    if job_id is None:
        raise HTTPException(status_code=503, detail="no reAPI key is set")
    request.app.state.overview.forget(name)  # the project card shows the newest job as the last activity
    start_job(request.app, job_id)  # a second start of the same job is a no-op
    request.app.state.db.set_setting("ui.last_generation", {key: values[key] for key in DEFAULTS} | req.options)
    target = f"/jobs/{job_id}"
    if request.headers.get("hx-request"):
        event = {"job-started": {"id": job_id, "url": target, "token": uuid.uuid4().hex}}
        return Response(status_code=204, headers={"HX-Trigger": json.dumps(event)})
    return RedirectResponse(target, status_code=303)


# --- reference upload -------------------------------------------------------------------


def _upload_refusal(request: Request, name: str, status: int, error: UserError) -> Response:
    if wants_json(request):
        return json_error(request, status, error.key, **error.params)
    return render(request, "upload_error.html", status_code=status, project=name, error=error)


def _placing_refused(request: Request, name: str, exc: OSError, paths: list[str], total: int) -> Response:
    """The NAS refused a file after `paths` were placed; those stay, and the message says how many."""
    error = file_system_error(exc)
    if paths:
        error = UserError(str(error), "error.upload_partly", count=len(paths), total=total)
    if wants_json(request):
        text = request.app.state.translator.t(current_language(request), error.key, **error.params)
        return JSONResponse({"error": text, "paths": paths}, status_code=500)
    return render(request, "upload_error.html", status_code=500, project=name, error=error, placed=bool(paths))


@router.post("/projects/{name}/references", response_model=None)
async def upload_references(request: Request, name: str) -> Response:
    project = project_or_404(request, name)
    limit = request.app.state.settings.upload_max_mb * 1024 * 1024
    refusal = length_refusal(request, limit)
    if refusal is not None:
        return _upload_refusal(request, name, *refusal)
    folder = project / request.app.state.settings.folder_references
    folder.mkdir(exist_ok=True)
    try:
        staged = await stage_uploads(request, folder, limit)
    except UserError as exc:
        status = 413 if exc.key == "error.upload_too_large" else 400
        return _upload_refusal(request, name, status, exc)
    except OSError as exc:
        return _upload_refusal(request, name, 500, file_system_error(exc))
    paths: list[str] = []
    try:
        for temp, filename, extension in staged:
            placed = await run_in_threadpool(place_without_overwrite, temp, folder,
                                             upload_stem(filename, "reference"), extension)
            paths.append(placed.relative_to(project).as_posix())
    except OSError as exc:
        for temp, _, _ in staged[len(paths):]:
            temp.unlink(missing_ok=True)
        return _placing_refused(request, name, exc, paths, len(staged))
    finally:
        request.app.state.overview.forget(name)
    if wants_json(request):
        return JSONResponse({"paths": paths}, status_code=201)
    return RedirectResponse(f"/projects/{quote(name)}/generate", status_code=303)


# --- job status -------------------------------------------------------------------------


def _job_or_404(request: Request, job_id: str) -> dict[str, Any]:
    job = request.app.state.jobs.get_job(job_id)
    if job is None:
        raise not_found()
    return job


def _status_context(request: Request, job: dict[str, Any]) -> dict[str, Any]:
    return {"job": job, "final": job["status"] in FINAL, "can_recheck": request.app.state.jobs.can_recheck(job),
            "partly_failed": partly_failed(job["error_message"])}


def reference_states(request: Request, job: dict[str, Any]) -> list[tuple[str, bool]]:
    """Each reference of the job in order, and whether its file is in the project."""
    try:
        project = project_dir(request.app.state.settings, job["project"])
    except NotFound:
        return [(path, False) for path in job["references"]]
    states = []
    for path in job["references"]:
        try:
            JobService._reference_file(project, path)
            states.append((path, True))
        except UserError:
            states.append((path, False))
    return states


@router.get("/jobs/{job_id}", response_class=HTMLResponse)
def job_page(request: Request, job_id: str) -> HTMLResponse:
    job = _job_or_404(request, job_id)
    return render(request, "job_status.html", references=reference_states(request, job),
                  **_status_context(request, job))


@router.get("/jobs/{job_id}/status", response_class=HTMLResponse)
def job_status(request: Request, job_id: str) -> HTMLResponse:
    job = _job_or_404(request, job_id)
    context = _status_context(request, job)
    # 286 tells htmx to stop polling.
    return render(request, "_job_status.html", status_code=286 if context["final"] else 200, **context)


@router.post("/jobs/{job_id}/recheck", response_model=None)
async def recheck_job(request: Request, job_id: str) -> Response:
    """Ask reAPI again for a failed or unknown job and fetch its images. Never resends."""
    _job_or_404(request, job_id)
    jobs = request.app.state.jobs
    if jobs.client is None:
        raise HTTPException(status_code=503, detail="no reAPI key is set")
    if not await run_in_threadpool(jobs.claim_recheck, job_id):
        raise HTTPException(status_code=409, detail="this job cannot be checked again")
    run_in_worker(request.app, jobs.continue_job, job_id)
    return RedirectResponse(f"/jobs/{job_id}", status_code=303)


@router.get("/projects/{name}/jobs", response_class=HTMLResponse)
def jobs_page(request: Request, name: str, part: str = "") -> HTMLResponse:
    """Running jobs first, then the newest; `part=list` answers only the list, which reloads itself while one runs."""
    project_or_404(request, name)
    with request.app.state.db.connect() as conn:
        rows = [
            dict(row)
            for row in conn.execute(
                f"""SELECT id, status, model_id, count, prompt, credits, estimated_credits, created_at
                    FROM jobs WHERE project = ?
                    ORDER BY status IN ({",".join("?" * len(ACTIVE))}) DESC, created_at DESC LIMIT ?""",
                (name, *ACTIVE, JOB_HISTORY_LIMIT),
            )
        ]
    context = {"project": name, "jobs": rows, "running": any(row["status"] in ACTIVE for row in rows)}
    if part == "list":
        return render(request, "_job_list.html", **context)
    return render(request, "jobs.html", limit=JOB_HISTORY_LIMIT, **context)


# --- costs and balance ------------------------------------------------------------------


def costs_summary(db: Database, project: str, now: datetime) -> dict[str, int]:
    """Credits charged for the project's jobs: today, the last 30 days (today included) and in all; UTC days."""
    today = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    with db.connect() as conn:
        # created_at is UTC ISO text (JobService.create_job), so comparing the text compares the times.
        row = conn.execute(
            """SELECT COALESCE(SUM(CASE WHEN created_at >= ? THEN credits END), 0) AS today,
                      COALESCE(SUM(CASE WHEN created_at >= ? THEN credits END), 0) AS days30,
                      COALESCE(SUM(credits), 0) AS total
               FROM jobs WHERE project = ? AND credits IS NOT NULL""",
            (today.isoformat(), (today - timedelta(days=COST_DAYS - 1)).isoformat(), project),
        ).fetchone()
    return dict(row)


@router.get("/projects/{name}/costs", response_class=HTMLResponse)
def costs_page(request: Request, name: str) -> HTMLResponse:
    project_or_404(request, name)
    summary = costs_summary(request.app.state.db, name, request.app.state.clock())
    with request.app.state.db.connect() as conn:
        rows = [
            dict(row)
            for row in conn.execute(
                """SELECT substr(created_at, 1, 7) AS month, model_id, channel, COUNT(*) AS jobs,
                          SUM(credits) AS credits
                   FROM jobs WHERE project = ? AND credits IS NOT NULL
                   GROUP BY month, model_id, channel ORDER BY month DESC, model_id, channel""",
                (name,),
            )
        ]
        unknown = conn.execute(
            """SELECT COUNT(*) AS jobs, COALESCE(SUM(estimated_credits), 0) AS estimate
               FROM jobs WHERE project = ? AND status = 'unknown' AND credits IS NULL""",
            (name,),
        ).fetchone()
    total = sum(row["credits"] for row in rows)
    return render(request, "costs.html", project=name, summary=summary, rows=rows, total=total,
                  unknown=dict(unknown))


@router.get("/balance", response_class=HTMLResponse)
def balance(request: Request) -> HTMLResponse:
    """Credit balance for the header, cached for 60 seconds; "—" when unknown."""
    state = request.app.state
    cache = state.balance_cache
    with state.balance_lock:  # parallel page loads ask reAPI once
        now = state.clock()
        if cache["at"] is None or now - cache["at"] >= BALANCE_CACHE:
            value = None
            if state.mcp is not None:
                try:
                    value = state.mcp.get_balance()
                except McpError:
                    value = None
            cache.update(at=state.clock(), value=value)
        value = cache["value"]
    return render(request, "_balance.html", balance=value)
