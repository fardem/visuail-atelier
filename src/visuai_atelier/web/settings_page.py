"""Settings page: reAPI key and addresses, account, folder template, hand-over test, server values, access log."""

from typing import Any

from fastapi import APIRouter, FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from .. import __version__
from ..config import Settings
from ..errors import UserError
from ..library import (LIBRARY_FOLDERS_SETTING, chosen_folders, clean_library_folders, library_folder_names,
                       recent_library)
from ..projects import FOLDER_TEMPLATE_SETTING, folder_template, parse_folder_template
from ..reapi.mcp import McpError
from ..reapi.services import ReapiFactory, apply_reapi_config, close_quietly
from ..reapi.settings import (
    DEFAULT_BASE_URL,
    DEFAULT_MCP_URL,
    ReapiConfig,
    env_leftovers,
    load_reapi_config,
    save_reapi_config,
    validate_reapi_url,
)
from ..users import MIN_PASSWORD_LENGTH
from .deps import current_project, render
from .generate import run_in_worker
from .pages import image_or_404, not_found

router = APIRouter()

# The keys that web/auth.py change_password puts into ?account_error=.
ACCOUNT_ERRORS = frozenset({
    "account.error.password_wrong",
    "account.error.password_mismatch",
    "account.error.password_short",
    "account.error.throttled",
})
REAPI_DEFAULTS = {"base_url": DEFAULT_BASE_URL, "mcp_url": DEFAULT_MCP_URL}
ACCESS_LOG_ROWS = 50
TEST_IMAGE_LIMIT = 500


def server_rows(settings: Settings) -> list[tuple[str, str]]:
    return [
        ("VERSION", __version__),
        ("BASE_DIR", str(settings.base_dir)),
        ("DATA_DIR", str(settings.data_dir)),
        ("PUBLIC_BASE_URL", settings.public_base_url),
        ("WEBTEMP_TTL_MINUTES", str(settings.webtemp_ttl_minutes)),
        ("WEBTEMP_DIRNAME", settings.webtemp_dirname),
        ("WEBTEMP_DELETE_ON_COMPLETE", str(settings.webtemp_delete_on_complete).lower()),
        ("HANDOVER_BACKEND", settings.handover_backend),
        ("FOLDER_INBOX", settings.folder_inbox),
        ("FOLDER_REFERENCES", settings.folder_references),
        ("FOLDER_IMAGES", settings.folder_images),
        ("FOLDER_ORIGINAL", settings.folder_original),
        ("FOLDER_META", settings.folder_meta),
        ("DEFAULT_LANGUAGE", settings.default_language),
        ("BASE_DIR_MARKER", settings.base_dir_marker or "—"),
        ("ACCESS_LOG_DAYS", str(settings.access_log_days)),
        ("THUMB_CACHE_DAYS", str(settings.thumb_cache_days)),
        ("THUMBNAIL_WORKERS", str(settings.thumbnail_workers)),
        ("UPLOAD_MAX_MB", str(settings.upload_max_mb)),
    ]


def settings_page_response(
    request: Request,
    status_code: int = 200,
    reapi_form: dict[str, str] | None = None,
    url_errors: dict[str, str] | None = None,
    template_text: str | None = None,
    **extra: Any,
) -> HTMLResponse:
    """The whole page; `reapi_form` and `template_text` hold what the user typed, shown again after a refusal."""
    state = request.app.state
    settings = state.settings
    project = current_project(request)
    chosen = chosen_folders(state.db)  # first in library_folder_names, so they are the ticked rows
    images = [image.rel_path for image in recent_library(settings, settings.base_dir / project, TEST_IMAGE_LIMIT)] if project else []
    with state.db.connect() as conn:
        access = [dict(row) for row in conn.execute(
            "SELECT * FROM webtemp_access ORDER BY id DESC LIMIT ?", (ACCESS_LOG_ROWS,)
        )]
    reapi = load_reapi_config(state.db)
    account_error = request.query_params.get("account_error")
    return render(
        request,
        "settings.html",
        status_code=status_code,
        reapi=reapi,
        reapi_form=reapi_form or {"base_url": reapi.base_url, "mcp_url": reapi.mcp_url},
        reapi_defaults=REAPI_DEFAULTS,
        url_errors=url_errors or {},
        env_leftovers=env_leftovers(settings),
        active_jobs=state.jobs.active_count(),
        account_saved=request.query_params.get("account") == "saved",
        account_error=account_error if account_error in ACCOUNT_ERRORS else None,
        min_password_length=MIN_PASSWORD_LENGTH,
        template_text="\n".join(folder_template(state.db, settings)) if template_text is None else template_text,
        template_saved=request.query_params.get("template") == "saved",
        library_rows=[(name, index < len(chosen)) for index, name in enumerate(library_folder_names(settings, chosen))],
        library_saved=request.query_params.get("library") == "saved",
        references_folder=settings.folder_references,
        images_folder=settings.folder_images,
        server_rows=server_rows(settings),
        ttl_minutes=settings.webtemp_ttl_minutes,
        images=images,
        access=access,
        **extra,
    )


@router.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request) -> HTMLResponse:
    return settings_page_response(request)


def _url_errors(form: dict[str, str]) -> dict[str, str]:
    errors = {}
    for field, value in form.items():
        try:
            validate_reapi_url(value)
        except UserError as exc:
            errors[field] = exc.key
    return errors


def _save_and_apply(app: FastAPI, api_key: str | None, base_url: str, mcp_url: str) -> tuple[ReapiConfig | None, bool]:
    """The saved config and apply_reapi_config's result; (None, False) and nothing saved if jobs run while the
    key is to be removed.
    """
    state = app.state
    # Held from the check to the swap, so no job is created in between (web/generate.py create_job_with_key).
    with state.reapi_lock:
        if api_key == "" and state.jobs.active_count() > 0:
            return None, False
        config = save_reapi_config(state.db, api_key, base_url, mcp_url)
        return config, apply_reapi_config(app, config)


def _balance_check(mcp: Any, api_key: str) -> dict[str, Any]:
    if mcp is None:
        return {"state": "no_key"}
    try:
        credits = mcp.get_balance()
    except McpError as exc:
        error = str(exc)
        if api_key:  # a server message may quote the key
            error = error.replace(api_key, "••••")
        return {"state": "failed", "error": error}
    return {"state": "ok", "credits": credits}


def _trial(factory: ReapiFactory, config: ReapiConfig) -> dict[str, Any]:
    """Ask for the balance with clients built only for this check; the running ones stay as they are."""
    if not config.has_key:
        return {"state": "no_key"}
    client, mcp = factory(config)
    try:
        return _balance_check(mcp, config.api_key)
    finally:
        close_quietly(client)
        close_quietly(mcp)


@router.post("/settings/reapi", response_class=HTMLResponse)
async def save_reapi(
    request: Request,
    api_key: str = Form(""),
    base_url: str | None = Form(None),
    mcp_url: str | None = Form(None),
    remove_key: str = Form(""),
) -> HTMLResponse:
    """Empty `api_key` keeps the stored key; the remove form sends only `remove_key=1`."""
    app = request.app
    stored = load_reapi_config(app.state.db)
    form = {
        "base_url": stored.base_url if base_url is None else base_url,
        "mcp_url": stored.mcp_url if mcp_url is None else mcp_url,
    }
    url_errors = _url_errors(form)
    if url_errors:
        return settings_page_response(request, 400, reapi_form=form, url_errors=url_errors)
    new_key = "" if remove_key == "1" else api_key.strip() or None
    config, first_client = await run_in_threadpool(_save_and_apply, app, new_key, form["base_url"], form["mcp_url"])
    if config is None:
        return settings_page_response(request, 409, reapi_error="settings.reapi.error.jobs_running")
    if first_client:
        run_in_worker(app, app.state.jobs.resume_pending)
    result = await run_in_threadpool(_balance_check, app.state.mcp, new_key) if new_key else None
    return settings_page_response(request, reapi_saved=True, reapi_test=result)


@router.post("/settings/reapi/test", response_class=HTMLResponse)
async def check_connection(
    request: Request, api_key: str = Form(""), base_url: str = Form(""), mcp_url: str = Form("")
) -> HTMLResponse:
    """The balance with the values in the form, saved or not; an empty key field uses the stored key."""
    app = request.app
    urls = {}
    for field, value in (("base_url", base_url), ("mcp_url", mcp_url)):
        try:
            urls[field] = validate_reapi_url(value)
        except UserError as exc:
            result = {"state": "bad_url", "field": field, "key": exc.key}
            return render(request, "_reapi_test.html", reapi_test=result)
    config = ReapiConfig(api_key.strip() or load_reapi_config(app.state.db).api_key, **urls)
    result = await run_in_threadpool(_trial, app.state.reapi_factory, config)
    return render(request, "_reapi_test.html", reapi_test=result)


@router.post("/settings/folder-template", response_model=None)
def save_folder_template(request: Request, folders: str = Form("")) -> HTMLResponse | RedirectResponse:
    try:
        paths = parse_folder_template(folders, request.app.state.settings)
    except UserError as exc:
        return settings_page_response(request, 400, template_text=folders, template_error=exc)
    request.app.state.db.set_setting(FOLDER_TEMPLATE_SETTING, paths)
    return RedirectResponse("/settings?template=saved#folder-template", status_code=303)


@router.post("/settings/library-folders")
def save_library_folders(request: Request, folders: list[str] = Form([])) -> RedirectResponse:
    names = clean_library_folders(folders, request.app.state.settings.folder_inbox)
    request.app.state.db.set_setting(LIBRARY_FOLDERS_SETTING, names)
    return RedirectResponse("/settings?library=saved#library-folders", status_code=303)


@router.post("/settings/webtemp-test", response_class=HTMLResponse)
def webtemp_test_link(request: Request, path: str = Form(...)) -> HTMLResponse:
    project = current_project(request)
    if project is None:
        raise not_found()
    file = image_or_404(request, project, path)
    try:
        publication = request.app.state.handover.publish([file])
    except ValueError:
        return settings_page_response(request, 400, test_error=True, selected_path=path)
    return settings_page_response(
        request,
        selected_path=path,
        test_link=publication.urls[0],
        test_expires=publication.expires_at.strftime("%Y-%m-%d %H:%M UTC"),
    )
