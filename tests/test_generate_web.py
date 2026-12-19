import io
import json
import os
import re
import threading
import time
import uuid
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

import pytest
from PIL import Image
from pydantic import SecretStr

from visuai_atelier import __version__
from visuai_atelier.i18n import Translator
from visuai_atelier.jobs import FINAL, JobRequest
from visuai_atelier.main import create_app
from visuai_atelier.models.catalog import model_key_for, resolve_choice
from visuai_atelier.projects import create_project
from visuai_atelier.reapi.client import ReapiError, TaskState
from visuai_atelier.reapi.mcp import McpError
from visuai_atelier.web import generate as generate_module

from .conftest import make_settings, signed_in
from .fake_models import use_no_reference_model, use_small_model
from .test_jobs import CDN, FakeClient

TEMPLATES = Path(__file__).parent.parent / "src" / "visuai_atelier" / "web" / "templates"
CATALOG = Path(__file__).parent.parent / "src" / "visuai_atelier" / "i18n" / "en.json"


class FakeMcp:
    def __init__(self, credits=10, balance=19921, error=None):
        self.credits = credits
        self.balance = balance
        self.error = error
        self.estimates: list[tuple[str, dict]] = []
        self.balance_calls = 0

    def estimate_cost(self, model, input):
        self.estimates.append((model, input))
        if self.error:
            raise self.error
        return self.credits

    def get_balance(self):
        self.balance_calls += 1
        if self.error:
            raise self.error
        return self.balance


def png_bytes(size=(16, 16), color="red", fmt="PNG") -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format=fmt)
    return buffer.getvalue()


@pytest.fixture
def web(tmp_path, clock):
    settings = make_settings(tmp_path, reapi_api_key=SecretStr("sk-test"))
    project = create_project(settings, "Film")
    (project / "References" / "sheet.png").write_bytes(png_bytes())
    reapi = FakeClient(states=[TaskState("completed", [f"{CDN}/0.png"], 10)])
    mcp = FakeMcp()
    app = create_app(settings, clock, reapi_client=reapi, mcp=mcp)
    with signed_in(app) as client:
        client.post("/projects/Film/select")
        yield SimpleNamespace(client=client, app=app, settings=settings, project=project, reapi=reapi, mcp=mcp,
                              clock=clock)


def form(**overrides) -> dict:
    values = {
        "client_token": "tok-1",
        "provider": "openai",
        "model": "gpt-image-2.6:sunburst",
        "channel": "standard",
        "aspect": "16:9",
        "tier": "Full HD",
        "quality": "max",
        "complexity": "high",
        "count": "1",
        "prompt": "F1 at the harbour",
        "estimated_credits": "10",
    }
    values.update(overrides)
    return values


def wait_final(app, job_id: str) -> dict:
    for _ in range(200):
        job = app.state.jobs.get_job(job_id)
        if job["status"] in FINAL:
            return job
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} did not finish")


def generate(web, **overrides) -> str:
    response = web.client.post("/projects/Film/generate", data=form(**overrides), follow_redirects=False)
    assert response.status_code == 303, response.text
    return response.headers["location"].rsplit("/", 1)[-1]


RADIO = re.compile(r'<input type="radio" name="([^"]+)" value="([^"]*)"([^>]*)>')


def radio_values(page: str, name: str) -> list[str]:
    values = [value for radio, value, _ in RADIO.findall(page) if radio == name]
    assert values, f"no radios {name}"
    return values


def checked(page: str, name: str) -> str:
    """The value of the one checked radio of a group; "" when none or several are checked."""
    found = [value for radio, value, rest in RADIO.findall(page) if radio == name and re.search(r"\bchecked\b", rest)]
    return found[0] if len(found) == 1 else ""


def main_part(page: str) -> str:
    """The page from the swapped part on, without the top bar and its forms."""
    return page[page.index('id="generate-main"'):]


# --- generate page and jobs -------------------------------------------------------------


def test_generate_page_has_library_context(web):
    page = web.client.get("/projects/Film/generate").text
    assert 'data-path="References/sheet.png"' in page


def test_generate_page_has_form_and_token(web):
    response = web.client.get("/projects/Film/generate")
    assert response.status_code == 200
    assert re.search(r'name="client_token" value="[0-9a-f]{32}"', response.text)
    assert 'hx-disabled-elt=' in response.text
    assert "/static/htmx.min.js" in response.text
    assert 'value="References/sheet.png"' in response.text


def test_generate_form_attributes_not_inherited(web):
    # Without this the price request inherits the form's hx-target/hx-select and replaces the page.
    form_tag = re.search(r"<form class=\"job-card\"[^>]*>", web.client.get("/projects/Film/generate").text)[0]
    assert 'hx-disinherit="*"' in form_tag


def test_generate_page_new_token_each_time(web):
    tokens = {re.search(r'name="client_token" value="([0-9a-f]{32})"', web.client.get("/projects/Film/generate").text)[1]
              for _ in range(2)}
    assert len(tokens) == 2


def test_generate_twice_same_token_one_job(web):
    first = generate(web)
    second = generate(web)
    assert first == second
    assert wait_final(web.app, first)["status"] == "completed"
    assert len(web.reapi.submits) == 1


def test_generate_reused_token_with_changed_form_refused(web):
    first = generate(web)
    wait_final(web.app, first)
    response = web.client.post("/projects/Film/generate", data=form(prompt="F1 at the harbour, day"))
    assert response.status_code == 409
    assert "already sent" in response.text
    assert "F1 at the harbour, day</textarea>" in response.text  # the user's edit is kept
    new_token = re.search(r'name="client_token" value="([0-9a-f]{32})"', response.text)[1]
    second = generate(web, client_token=new_token, prompt="F1 at the harbour, day")
    assert second != first
    wait_final(web.app, second)
    assert len(web.reapi.submits) == 2


def htmx_submit(web, **overrides):
    return web.client.post("/projects/Film/generate", data=form(**overrides), headers={"HX-Request": "true"})


def test_htmx_submit_stays_on_the_page(web):
    r = htmx_submit(web)
    assert r.status_code == 204
    assert "HX-Redirect" not in r.headers
    event = json.loads(r.headers["HX-Trigger"])["job-started"]
    assert event["url"] == f"/jobs/{event['id']}" and event["token"] != "tok-1"
    assert re.fullmatch(r"[0-9a-f]{32}", event["token"])
    assert wait_final(web.app, event["id"])["status"] == "completed"


def test_same_token_twice_makes_one_job(web):
    first = json.loads(htmx_submit(web).headers["HX-Trigger"])["job-started"]
    second = htmx_submit(web)
    assert second.status_code == 204
    assert json.loads(second.headers["HX-Trigger"])["job-started"]["id"] == first["id"]
    wait_final(web.app, first["id"])
    with web.app.state.db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 1
    assert len(web.reapi.submits) == 1


def test_plain_submit_still_redirects(web):
    r = web.client.post("/projects/Film/generate", data=form(), follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/jobs/")


def test_htmx_submit_error_returns_the_page(web):
    r = htmx_submit(web, count="x")
    assert r.status_code == 400 and 'id="generate-main"' in r.text and "HX-Trigger" not in r.headers


def make_job(web, **overrides) -> str:
    values = {"project": "Film", "family": "gpt-image-2.6", "variant": "sunburst", "channel": "standard",
              "prompt": "F1 at the harbour", "references": [], "aspect": "16:9", "tier": "Full HD",
              "options": {"quality": "max", "complexity": "high"}, "count": 1}
    values.update(overrides)
    return web.app.state.jobs.create_job(JobRequest(**values), uuid.uuid4().hex)


def test_last_job_line(web):
    assert web.client.get("/projects/Film/last-job").text.strip() == ""
    job_id = make_job(web)  # stays queued: nothing runs it
    web.clock.advance(minutes=4, seconds=10)
    line = web.client.get("/projects/Film/last-job").text
    assert f'href="/jobs/{job_id}"' in line
    assert "Queued" in line and "4 min ago" in line
    assert 'hx-trigger="every 2s"' in line and 'hx-swap="outerHTML"' in line
    assert 'hx-get="/projects/Film/last-job"' in line


def test_last_job_line_finished_stops_polling_and_counts_inbox(web):
    job_id = json.loads(htmx_submit(web).headers["HX-Trigger"])["job-started"]["id"]
    wait_final(web.app, job_id)
    line = web.client.get("/projects/Film/last-job").text
    assert "Done" in line and "every 2s" not in line
    assert "1 in the inbox" in line


def test_last_job_line_shows_the_newest_job_of_the_project(web):
    make_job(web)
    web.clock.advance(minutes=1)
    newest = make_job(web, prompt="newer")
    create_project(web.settings, "Other")
    web.clock.advance(minutes=1)
    web.app.state.jobs.create_job(JobRequest(**{**make_job_kwargs(), "project": "Other"}), uuid.uuid4().hex)
    assert f'href="/jobs/{newest}"' in web.client.get("/projects/Film/last-job").text


def make_job_kwargs() -> dict:
    return {"project": "Film", "family": "gpt-image-2.6", "variant": "sunburst", "channel": "standard",
            "prompt": "x", "references": [], "aspect": "16:9", "tier": "Full HD", "count": 1}


def test_generate_page_loads_the_last_job_line(web):
    page = web.client.get("/projects/Film/generate").text
    assert 'hx-get="/projects/Film/last-job"' in page and "job-started from:body" in page


def test_from_job_prefills_the_form(web):
    job_id = make_job(web, prompt="Prefilled prompt", aspect="1:1", tier="2K", count=2,
                      references=["References/sheet.png"], options={"quality": "high", "complexity": "low"})
    page = web.client.get(f"/projects/Film/generate?from={job_id}").text
    assert f'data-from-job="{job_id}"' in page
    assert "Prefilled prompt</textarea>" in page
    assert checked(page, "model") == "gpt-image-2.6:sunburst"
    assert checked(page, "aspect") == "1:1"
    assert checked(page, "tier") == "2K"
    assert checked(page, "count") == "2"
    assert 'name="references" value="References/sheet.png"' in page


def test_from_job_drops_missing_references(web):
    (web.project / "References" / "gone.png").write_bytes(png_bytes())
    job_id = make_job(web, references=["References/sheet.png", "References/gone.png"])
    (web.project / "References" / "gone.png").unlink()
    page = web.client.get(f"/projects/Film/generate?from={job_id}").text
    assert 'name="references" value="References/sheet.png"' in page
    assert 'name="references" value="References/gone.png"' not in page
    assert "References/gone.png" in page and "Left out" in page


def test_from_job_with_a_model_that_is_gone_shows_a_valid_choice(web):
    job_id = make_job(web)
    with web.app.state.db.connect() as conn:
        conn.execute("UPDATE jobs SET family = 'gone', variant = '', aspect = '3:7', tier = 'Huge'")
    page = web.client.get(f"/projects/Film/generate?from={job_id}")
    assert page.status_code == 200
    assert checked(page.text, "model") == "gpt-image-2.6:sunburst"


def test_from_job_of_another_project_is_404(web):
    create_project(web.settings, "Other")
    job_id = web.app.state.jobs.create_job(JobRequest(**{**make_job_kwargs(), "project": "Other"}), "tok-other")
    assert web.client.get(f"/projects/Film/generate?from={job_id}").status_code == 404


def test_from_unknown_job_is_404(web):
    assert web.client.get("/projects/Film/generate?from=nope").status_code == 404


def test_price_line_shows_size(web):
    text = web.client.post("/projects/Film/estimate", data=form(count="2")).text
    assert "≈ 10 credits" in text and "$0.010" in text
    assert "2 × 1920 × 1080" in text


def test_price_line_unknown_has_no_size(web):
    web.mcp.credits = None
    text = web.client.post("/projects/Film/estimate", data=form()).text
    assert "Price unknown" in text and "×" not in text


def test_model_key_for():
    assert model_key_for("gpt-image-2.6", "sunburst") == ("openai", "gpt-image-2.6:sunburst")
    assert model_key_for("nano-banana-3", "") == ("google", "nano-banana-3")
    assert model_key_for("gone", "") is None


def test_generate_stores_job_and_result(web):
    job = wait_final(web.app, generate(web))
    assert job["status"] == "completed"
    assert job["estimated_credits"] == 10
    assert web.reapi.submits[0]["size"] == "1920x1088"
    assert len(job["results"]) == 1


def test_generate_with_references_uses_public_urls(web):
    job = wait_final(web.app, generate(web, references=["References/sheet.png"]))
    assert job["references"] == ["References/sheet.png"]
    [url] = web.reapi.submits[0]["image_urls"]
    assert url.startswith("https://atelier.example.com/webtemp/") and url.endswith("/ref-01.png")


def test_generate_invalid_shows_error(web):
    response = web.client.post("/projects/Film/generate", data=form(prompt="   "))
    assert response.status_code == 400
    assert "prompt" in response.text.lower()
    assert web.reapi.submits == []


def test_generate_rejects_reference_outside_project(web):
    response = web.client.post("/projects/Film/generate", data=form(references=["../Film/x.png"]))
    assert response.status_code == 400
    assert web.reapi.submits == []


def test_generate_remembers_last_settings(web):
    wait_final(web.app, generate(web, model="gpt-image-2.6:flare", channel="adobe", aspect="9:16", tier="QHD",
                                 count="2"))
    page = web.client.get("/projects/Film/generate").text
    assert checked(page, "model") == "gpt-image-2.6:flare"
    assert checked(page, "channel") == "adobe"
    assert checked(page, "aspect") == "9:16"
    assert checked(page, "tier") == "QHD"
    assert checked(page, "count") == "2"


def test_generate_without_key(client, settings):
    create_project(settings, "Film")
    page = client.get("/projects/Film/generate")
    assert page.status_code == 200
    assert "Generating is not configured" in page.text
    response = client.post("/projects/Film/generate", data=form())
    assert response.status_code == 503


def job_rows(app) -> int:
    with app.state.db.connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]


def test_key_removed_while_the_form_is_read_stores_no_job(web, monkeypatch):
    build = generate_module.job_request

    def remove_key_then_build(*args):
        web.app.state.jobs.client = None
        return build(*args)

    monkeypatch.setattr(generate_module, "job_request", remove_key_then_build)
    response = web.client.post("/projects/Film/generate", data=form(), follow_redirects=False)
    assert response.status_code == 503
    assert job_rows(web.app) == 0


def test_job_is_created_under_the_reapi_lock(web, monkeypatch):
    jobs = web.app.state.jobs
    create = jobs.create_job
    free = []

    def probe():
        acquired = web.app.state.reapi_lock.acquire(blocking=False)
        free.append(acquired)
        if acquired:
            web.app.state.reapi_lock.release()

    def create_and_probe(*args):
        other = threading.Thread(target=probe)
        other.start()
        other.join()
        return create(*args)

    monkeypatch.setattr(jobs, "create_job", create_and_probe)
    generate(web)
    assert free == [False]


def test_generate_unknown_project_404(web):
    assert web.client.get("/projects/Nope/generate").status_code == 404


# --- price --------------------------------------------------------------------------------


def test_estimate_shows_price(web):
    response = web.client.post("/projects/Film/estimate", data=form())
    assert response.status_code == 200
    assert "10" in response.text and "$0.010" in response.text
    assert 'name="estimated_credits" value="10"' in response.text
    [(model, payload)] = web.mcp.estimates
    assert model == "gpt-image-2.6-sunburst"
    assert "model" not in payload
    assert payload["size"] == "1920x1088" and payload["n"] == 1


def test_estimate_passes_count_and_references(web):
    web.client.post("/projects/Film/estimate", data=form(count="3", references=["References/sheet.png"]))
    [(model, payload)] = web.mcp.estimates
    assert payload["n"] == 3
    assert len(payload["image_urls"]) == 1


def test_estimate_without_prompt_still_prices(web):
    response = web.client.post("/projects/Film/estimate", data=form(prompt=""))
    assert "$0.010" in response.text


def test_estimate_failure_shows_unknown(web):
    web.mcp.error = McpError("unreachable")
    response = web.client.post("/projects/Film/estimate", data=form())
    assert response.status_code == 200
    assert "Price unknown" in response.text
    assert 'name="estimated_credits" value=""' in response.text


def test_estimate_null_price_shows_unknown(web):
    web.mcp.credits = None
    assert "Price unknown" in web.client.post("/projects/Film/estimate", data=form()).text


def test_estimate_without_key_shows_unknown(client, settings):
    create_project(settings, "Film")
    assert "Price unknown" in client.post("/projects/Film/estimate", data=form()).text


# --- reference upload ---------------------------------------------------------------------

JSON = {"Accept": "application/json"}


def test_json_upload_returns_paths(web):
    files = [("files", ("Jacke.png", png_bytes(), "image/png"))]
    response = web.client.post("/projects/Film/references", files=files, headers=JSON)
    assert response.status_code == 201
    assert response.json() == {"paths": ["References/Jacke.png"]}
    assert (web.project / "References" / "Jacke.png").is_file()


def test_json_upload_keeps_order(web):
    files = [("files", ("b.png", png_bytes(), "image/png")), ("files", ("a.png", png_bytes(), "image/png"))]
    response = web.client.post("/projects/Film/references", files=files, headers=JSON)
    assert response.json() == {"paths": ["References/b.png", "References/a.png"]}


def test_json_upload_refuses_non_image(web):
    files = [("files", ("good.png", png_bytes(), "image/png")), ("files", ("evil.png", b"<script>", "image/png"))]
    response = web.client.post("/projects/Film/references", files=files, headers=JSON)
    assert response.status_code == 400
    assert "evil.png" in response.json()["error"]
    assert sorted(p.name for p in (web.project / "References").iterdir()) == ["sheet.png"]


def test_json_upload_error_is_translated(web):
    web.client.post("/language", data={"lang": "de"})
    files = [("files", ("evil.png", b"<script>", "image/png"))]
    error = web.client.post("/projects/Film/references", files=files, headers=JSON).json()["error"]
    assert "evil.png ist kein PNG-, JPEG- oder WebP-Bild" in error


def test_json_upload_too_large(tmp_path, clock):
    settings = make_settings(tmp_path, upload_max_mb=1)
    create_project(settings, "Film")
    with signed_in(create_app(settings, clock)) as client:
        big = png_bytes(size=(1500, 1500), color="white") + bytes(range(256)) * 8192
        response = client.post("/projects/Film/references", files=[("files", ("big.png", big, "image/png"))],
                               headers=JSON)
    assert response.status_code == 413
    assert "error" in response.json()


def test_form_upload_unchanged(web):
    files = [("files", ("a.png", png_bytes(), "image/png"))]
    response = web.client.post("/projects/Film/references", files=files, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/projects/Film/generate"



def test_upload_saves_into_references(web):
    files = [("files", ("F1 face.png", png_bytes(), "image/png")), ("files", ("jacket.jpg", png_bytes(fmt="JPEG"), "image/jpeg"))]
    response = web.client.post("/projects/Film/references", files=files, follow_redirects=False)
    assert response.status_code == 303
    assert (web.project / "References" / "F1 face.png").is_file()
    assert (web.project / "References" / "jacket.jpg").is_file()


def test_upload_extension_follows_content(web):
    files = [("files", ("photo.png", png_bytes(fmt="JPEG"), "image/png"))]
    web.client.post("/projects/Film/references", files=files)
    assert (web.project / "References" / "photo.jpg").is_file()


def phone_jpeg_bytes() -> bytes:
    """A JPEG with a second embedded picture (gain map, depth), read by Pillow as MPO."""
    buffer = io.BytesIO()
    Image.new("RGB", (32, 24), "green").save(buffer, format="MPO", save_all=True,
                                             append_images=[Image.new("RGB", (8, 6), "blue")])
    return buffer.getvalue()


def test_upload_takes_a_phone_jpeg(web):
    files = [("files", ("IMG_0001.JPG", phone_jpeg_bytes(), "image/jpeg"))]
    response = web.client.post("/projects/Film/references", files=files, headers=JSON)
    assert response.status_code == 201
    assert response.json() == {"paths": ["References/IMG_0001.jpg"]}
    details = web.client.get("/projects/Film/details", params={"path": "References/IMG_0001.jpg"}).text
    assert "<dd>32 × 24 · JPEG · " in details


def test_job_with_a_phone_jpeg_reference_is_sent(web):
    (web.project / "References" / "IMG_0002.jpg").write_bytes(phone_jpeg_bytes())
    job = wait_final(web.app, generate(web, references=["References/IMG_0002.jpg"]))
    assert job["status"] == "completed", job["error_message"]
    [url] = web.reapi.submits[0]["image_urls"]
    assert url.endswith("/ref-01.jpg")


def test_upload_rejects_non_image(web):
    files = [("files", ("evil.png", b"<script>alert(1)</script>", "image/png"))]
    response = web.client.post("/projects/Film/references", files=files)
    assert response.status_code == 400
    assert not (web.project / "References" / "evil.png").exists()
    assert sorted(p.name for p in (web.project / "References").iterdir()) == ["sheet.png"]


def test_upload_rejects_gif(web):
    files = [("files", ("anim.gif", png_bytes(fmt="GIF"), "image/gif"))]
    assert web.client.post("/projects/Film/references", files=files).status_code == 400


def test_upload_does_not_overwrite(web):
    original = (web.project / "References" / "sheet.png").read_bytes()
    for _ in range(2):
        web.client.post("/projects/Film/references", files=[("files", ("sheet.png", png_bytes(color="blue"), "image/png"))])
    assert (web.project / "References" / "sheet.png").read_bytes() == original
    assert (web.project / "References" / "sheet-2.png").is_file()
    assert (web.project / "References" / "sheet-3.png").is_file()


def refuse_after(monkeypatch, placed: int) -> None:
    """The file system takes `placed` uploads, then refuses the next."""
    place = generate_module.place_without_overwrite
    calls = []

    def flaky(*args):
        calls.append(args)
        if len(calls) > placed:
            raise PermissionError(13, "Permission denied")
        return place(*args)

    monkeypatch.setattr(generate_module, "place_without_overwrite", flaky)


def three_files() -> list:
    return [("files", (f"{name}.png", png_bytes(), "image/png")) for name in ("a", "b", "c")]


def test_json_upload_refused_while_placing_keeps_placed_files_and_no_temps(web, monkeypatch):
    refuse_after(monkeypatch, 1)
    response = web.client.post("/projects/Film/references", files=three_files(), headers=JSON)
    assert response.status_code == 500
    assert response.json() == {
        "error": "1 of 3 files were uploaded. The file system refused the others, for example because of missing "
                 "write permission.",
        "paths": ["References/a.png"],
    }
    assert sorted(p.name for p in (web.project / "References").iterdir()) == ["a.png", "sheet.png"]


def test_json_upload_refused_before_the_first_file_names_the_file_system(web, monkeypatch):
    refuse_after(monkeypatch, 0)
    response = web.client.post("/projects/Film/references", files=three_files(), headers=JSON)
    assert response.status_code == 500
    assert response.json() == {"error": json.loads(CATALOG.read_text("utf-8"))["error.file_system"], "paths": []}
    assert sorted(p.name for p in (web.project / "References").iterdir()) == ["sheet.png"]


def test_form_upload_refused_while_placing_does_not_say_nothing_was_uploaded(web, monkeypatch):
    refuse_after(monkeypatch, 2)
    response = web.client.post("/projects/Film/references", files=three_files())
    assert response.status_code == 500
    assert "2 of 3 files were uploaded." in response.text
    assert "Nothing was uploaded" not in response.text
    assert sorted(p.name for p in (web.project / "References").iterdir()) == ["a.png", "b.png", "sheet.png"]


@pytest.mark.parametrize("name,expected", [("../../evil.png", "evil.png"), ("CON.png", "reference.png"), ("_x.png", "reference.png")])
def test_upload_sanitizes_names(web, name, expected):
    web.client.post("/projects/Film/references", files=[("files", (name, png_bytes(), "image/png"))])
    assert (web.project / "References" / expected).is_file()
    assert not (web.settings.base_dir / "evil.png").exists()


# --- job status ---------------------------------------------------------------------------


def test_status_shows_error_with_request_id(web):
    web.reapi.submit_error = ReapiError(400, 20003, "Invalid parameter value: size", "req_77")
    job_id = generate(web)
    wait_final(web.app, job_id)
    response = web.client.get(f"/jobs/{job_id}/status")
    assert response.status_code == 286  # tells htmx to stop polling
    assert "20003" in response.text and "req_77" in response.text and "Invalid parameter value" in response.text


def test_status_polls_while_running(web):
    job_id = web.app.state.jobs.create_job(
        JobRequest("Film", "gpt-image-2.6", "sunburst", "standard", "p", [], "16:9", "Full HD"), "queued-only"
    )
    response = web.client.get(f"/jobs/{job_id}/status")
    assert response.status_code == 200
    assert 'hx-trigger="every 2s"' in response.text


def test_job_page_shows_result_link(web):
    job_id = generate(web)
    wait_final(web.app, job_id)
    page = web.client.get(f"/jobs/{job_id}")
    assert page.status_code == 200
    assert "/projects/Film/inbox" in page.text


def test_job_page_unknown_404(web):
    assert web.client.get("/jobs/nope").status_code == 404
    assert web.client.get("/jobs/nope/status").status_code == 404


def test_job_page_offers_again_with_these_settings(web):
    web.reapi.submit_error = ReapiError(400, 20003, "Invalid parameter value: size", "req_77")
    failed = generate(web)
    assert wait_final(web.app, failed)["status"] == "failed"
    queued = web.app.state.jobs.create_job(
        JobRequest("Film", "gpt-image-2.6", "sunburst", "standard", "p", [], "16:9", "Full HD"), "queued-only"
    )
    for job_id in (failed, queued):
        page = web.client.get(f"/jobs/{job_id}").text
        assert f'href="/projects/Film/generate?from={job_id}">Repeat with these settings</a>' in page


def lightbox_link(page: str, job_id: str) -> str:
    return re.search(rf'<a [^>]*data-lightbox="job-{job_id}"[^>]*>', page).group(0)


def test_job_results_open_the_lightbox(web):
    job_id = generate(web)
    [result] = wait_final(web.app, job_id)["results"]
    inbox = result["inbox_path"]
    for page in (web.client.get(f"/jobs/{job_id}").text, web.client.get(f"/jobs/{job_id}/status").text):
        link = lightbox_link(page, job_id)
        assert f'href="/files/Film/{inbox}"' in link and f'data-src="/files/Film/{inbox}"' in link
        assert f'data-details="/projects/Film/details?path={inbox}&amp;from=job"' in link
        assert f'data-delete="/results/{result["id"]}/discard"' in link
        assert 'data-restore="/projects/Film/trash/restore"' in link
    web.client.post(f"/results/{result['id']}/save", data={"asset_id": "F1", "target": "Images", "filename": "F1_v1.png"})
    link = lightbox_link(web.client.get(f"/jobs/{job_id}").text, job_id)
    assert 'data-src="/files/Film/Images/F1_v1.png"' in link
    assert 'data-delete="/projects/Film/images/delete"' in link


# --- inbox --------------------------------------------------------------------------------


def completed_result(web) -> dict:
    job = wait_final(web.app, generate(web, client_token=f"tok-{time.time_ns()}"))
    return job["results"][0]


def test_inbox_lists_results(web):
    result = completed_result(web)
    page = web.client.get("/projects/Film/inbox")
    assert page.status_code == 200
    assert result["inbox_path"] in page.text
    assert f'/results/{result["id"]}/save' in page.text


def test_save_form_prefills_suggestion(web):
    completed_result(web)
    (web.project / "Images" / "F1_v1.png").write_bytes(png_bytes())
    web.app.state.db.set_setting("ui.last_asset_id", "F1")
    page = web.client.get("/projects/Film/inbox").text
    assert 'name="asset_id" value="F1"' in page
    assert 'name="filename" value="F1_v2.png"' in page


def test_suggest_endpoint(web):
    (web.project / "Images" / "F1-K1_v1.png").write_bytes(png_bytes())
    response = web.client.get("/projects/Film/suggest", params={"asset_id": "F1-K1", "target": "Images"})
    assert 'value="F1-K1_v2.png"' in response.text
    bad = web.client.get("/projects/Film/suggest", params={"asset_id": "a/b", "target": "Images"})
    assert bad.status_code == 200 and 'value=""' in bad.text


def test_save_route_moves_file(web):
    result = completed_result(web)
    response = web.client.post(f"/results/{result['id']}/save",
                               data={"asset_id": "F1", "target": "Images", "filename": "F1_v1.png"}, follow_redirects=False)
    assert response.status_code == 303
    assert (web.project / "Images" / "F1_v1.png").is_file()
    assert web.app.state.db.get_setting("ui.last_asset_id") == "F1"
    assert result["inbox_path"] not in web.client.get("/projects/Film/inbox").text


def test_job_status_offers_download(web):
    result = completed_result(web)
    html = web.client.get(f"/jobs/{result['job_id']}/status").text
    assert (f'<a class="icon" href="/files/Film/{quote(result["inbox_path"])}?download=1" download title="Download" '
            f'aria-label="Download: {result["inbox_path"]}"><svg') in html
    assert '<div class="tile-tools">' in html


def test_inbox_offers_download(web):
    result = completed_result(web)
    html = web.client.get("/projects/Film/inbox").text
    image_part = html[html.index('<div class="tile-image">'):html.index('</figure>')]
    assert f'<a class="icon" href="/files/Film/{quote(result["inbox_path"])}?download=1" download title="Download"' in image_part


@pytest.mark.parametrize("lang,label", [("de", "Herunterladen"), ("tr", "İndir")])
def test_download_label_translated(web, lang, label):
    completed_result(web)
    web.client.post("/language", data={"lang": lang})
    assert f'download title="{label}" aria-label="{label}: ' in web.client.get("/projects/Film/inbox").text


def test_job_status_page_hides_moved_results(web):
    result = completed_result(web)
    web.client.post(f"/results/{result['id']}/save", data={"asset_id": "F1", "target": "Images", "filename": "F1_v1.png"})
    create_project(web.settings, "Other")
    assert "Images/F1_v1.png" in web.client.get(f"/jobs/{result['job_id']}/status").text
    response = web.client.post("/projects/Film/gallery/move", follow_redirects=False, data={
        "path": "Images", "names": ["F1_v1.png"], "target_project": "Other", "target_path": "Images"})
    assert response.status_code == 303
    assert "F1_v1.png" not in web.client.get(f"/jobs/{result['job_id']}/status").text
    assert (web.settings.base_dir / "Other" / "Images" / "F1_v1.png").is_file()


def test_job_status_page_hides_deleted_results(web):
    result = completed_result(web)
    web.client.post(f"/results/{result['id']}/save", data={"asset_id": "F1", "target": "Images", "filename": "F1_v1.png"})
    response = web.client.post("/projects/Film/gallery/delete", follow_redirects=False,
                               data={"path": "Images", "names": ["F1_v1.png"]})
    assert response.status_code == 303
    assert "F1_v1.png" not in web.client.get(f"/jobs/{result['job_id']}/status").text


def test_job_status_page_shows_result_again_after_moving_back(web):
    result = completed_result(web)
    web.client.post(f"/results/{result['id']}/save", data={"asset_id": "F1", "target": "Images", "filename": "F1_v1.png"})
    create_project(web.settings, "Other")
    for source, target in (("Film", "Other"), ("Other", "Film")):
        web.client.post(f"/projects/{source}/gallery/move", data={
            "path": "Images", "names": ["F1_v1.png"], "target_project": target, "target_path": "Images"})
    assert "Images/F1_v1.png" in web.client.get(f"/jobs/{result['job_id']}/status").text


def test_save_file_system_error_is_explained(web, monkeypatch):
    result = completed_result(web)

    def refused(*args, **kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr("visuai_atelier.web.inbox.save_result", refused)
    response = web.client.post(f"/results/{result['id']}/save",
                               data={"asset_id": "F1", "target": "Images", "filename": "F1_v1.png"})
    assert response.status_code == 500
    assert "The file system refused the change" in response.text


def test_reference_upload_without_length_has_its_own_message(web):
    def body():
        yield b"--x\r\n"

    response = web.client.post("/projects/Film/references", content=body(),
                               headers={"content-type": "multipart/form-data; boundary=x"})
    assert response.status_code == 411
    assert "did not send the size of the upload" in response.text


def test_save_route_existing_name_shows_error(web):
    result = completed_result(web)
    (web.project / "Images" / "F1_v1.png").write_bytes(b"keep")
    response = web.client.post(f"/results/{result['id']}/save", data={"asset_id": "F1", "target": "Images", "filename": "F1_v1.png"})
    assert response.status_code == 409
    assert (web.project / "Images" / "F1_v1.png").read_bytes() == b"keep"


def test_save_route_invalid_target(web):
    result = completed_result(web)
    response = web.client.post(f"/results/{result['id']}/save", data={"asset_id": "F1", "target": "../x", "filename": "F1_v1.png"})
    assert response.status_code == 400


def test_discard_route(web):
    result = completed_result(web)
    response = web.client.post(f"/results/{result['id']}/discard", follow_redirects=False)
    assert response.status_code == 303
    assert not (web.project / result["inbox_path"]).exists()
    assert (web.project / result["original_path"]).exists()


def test_result_routes_unknown_404(web):
    assert web.client.post("/results/nope/discard").status_code == 404
    assert web.client.post("/results/nope/save", data={"target": "Images", "filename": "a.png"}).status_code == 404


# --- costs and balance --------------------------------------------------------------------


def test_costs_sum_per_model(web):
    db = web.app.state.db
    rows = [
        ("j1", "gpt-image-2.6-sunburst", "standard", 10, "2026-12-01T10:00:00+00:00"),
        ("j2", "gpt-image-2.6-sunburst", "standard", 20, "2026-12-05T10:00:00+00:00"),
        ("j3", "gpt-image-2.6-flare-adobe", "adobe", 35, "2026-12-06T10:00:00+00:00"),
        ("j4", "gpt-image-2.6-sunburst", "standard", 10, "2026-11-30T10:00:00+00:00"),
    ]
    with db.connect() as conn:
        for job_id, model, channel, credits, created in rows:
            conn.execute(
                """INSERT INTO jobs (id, client_token, project, family, variant, model_id, channel, prompt, references_json,
                       options_json, aspect, tier, target_width, target_height, count, status, credits, created_at)
                   VALUES (?, ?, 'Film', 'gpt-image-2.6', 'sunburst', ?, ?, 'p', '[]', '{}', '16:9', 'Full HD', 1920, 1080, 1,
                       'completed', ?, ?)""",
                (job_id, job_id, model, channel, credits, created),
            )
    page = web.client.get("/projects/Film/costs").text
    rows_html = re.findall(r"<tr class=\"cost\">(.*?)</tr>", page, re.S)
    flat = [re.sub(r"<[^>]+>", "|", row) for row in rows_html]
    assert any("2026-12" in r and "gpt-image-2.6-sunburst" in r and "|30|" in r for r in flat)
    assert any("2026-12" in r and "gpt-image-2.6-flare-adobe" in r and "|35|" in r for r in flat)
    assert any("2026-11" in r and "|10|" in r for r in flat)
    assert "75" in page and "$0.075" in page


def test_balance_shows_credits(web):
    response = web.client.get("/balance")
    assert "19921" in response.text and "$19.92" in response.text


def test_balance_failure_shows_dash(web):
    web.mcp.error = McpError("down")
    assert web.client.get("/balance").text.strip().endswith("—") or "—" in web.client.get("/balance").text


def test_balance_without_key_shows_dash(client):
    assert "—" in client.get("/balance").text


def test_balance_cached_for_60_seconds(web):
    web.client.get("/balance")
    web.client.get("/balance")
    assert web.mcp.balance_calls == 1
    web.clock.advance(seconds=61)
    web.client.get("/balance")
    assert web.mcp.balance_calls == 2


def test_header_loads_balance_lazily(web):
    page = web.client.get("/").text
    assert 'hx-get="/balance"' in page
    assert web.mcp.balance_calls == 0


def test_nav_links_for_current_project(web):
    page = web.client.get("/").text
    for path in ("/projects/Film/generate", "/projects/Film/inbox", "/projects/Film/costs"):
        assert path in page


# --- language and safety ------------------------------------------------------------------


def test_ui_strings_translated(web):
    web.client.post("/language", data={"lang": "de"})
    page = web.client.get("/projects/Film/generate").text
    assert "Generieren" in page
    web.client.post("/language", data={"lang": "tr"})
    assert "Oluştur" in web.client.get("/projects/Film/generate").text


def test_all_template_keys_exist():
    catalog = json.loads(CATALOG.read_text("utf-8"))
    used = set()
    for template in TEMPLATES.glob("*.html"):
        used |= set(re.findall(r"""\bt\(\s*['"]([a-z0-9_.]+)['"]""", template.read_text("utf-8")))
    missing = sorted(key for key in used if key not in catalog)
    assert not missing, missing


@pytest.mark.parametrize("headers", [{"Origin": "https://evil.example"}, {"Sec-Fetch-Site": "cross-site"},
                                     {"Sec-Fetch-Site": "same-site"}])
def test_cross_site_post_rejected(web, headers):
    response = web.client.post("/projects/Film/generate", data=form(), headers=headers)
    assert response.status_code == 403
    assert web.reapi.submits == []


@pytest.mark.parametrize("headers", [{"Origin": "http://testserver"}, {"Origin": "https://atelier.example.com"},
                                     {"Sec-Fetch-Site": "same-origin"}, {}])
def test_same_origin_post_allowed(web, headers):
    response = web.client.post("/language", data={"lang": "de"}, headers=headers, follow_redirects=False)
    assert response.status_code == 303


def test_webtemp_get_not_affected_by_origin_check(web):
    response = web.client.get("/webtemp/x/y", headers={"Sec-Fetch-Site": "cross-site"})
    assert response.status_code == 404



# --- translated errors, uploads, price, balance, check again, history --------------------


@pytest.mark.parametrize("lang,overrides,expected", [
    ("de", {"prompt": "   "}, "Der Prompt ist leer"),
    ("tr", {"prompt": "   "}, "Prompt boş"),
    ("de", {"count": "11"}, "Anzahl der Bilder muss zwischen 1 und 10 liegen"),
    ("de", {"count": "zwei"}, "Anzahl der Bilder muss eine Zahl sein"),
    ("de", {"references": ["References/fehlt.png"]}, "Referenz nicht gefunden: References/fehlt.png"),
    ("de", {"tier": "8K"}, "Unbekannte Größe"),
])
def test_generate_errors_translated(web, lang, overrides, expected):
    web.client.post("/language", data={"lang": lang})
    response = web.client.post("/projects/Film/generate", data=form(**overrides))
    assert response.status_code == 400
    assert expected in response.text
    assert web.reapi.submits == []


def test_generate_too_many_references_translated(web):
    refs = []
    for i in range(17):
        (web.project / "References" / f"r{i}.png").write_bytes(png_bytes())
        refs.append(f"References/r{i}.png")
    web.client.post("/language", data={"lang": "de"})
    response = web.client.post("/projects/Film/generate", data=form(references=refs))
    assert response.status_code == 400
    assert "Höchstens 16 Referenzen" in response.text


def test_upload_errors_translated(web):
    web.client.post("/language", data={"lang": "de"})
    files = [("files", ("evil.png", b"<script>", "image/png"))]
    assert "evil.png ist kein PNG-, JPEG- oder WebP-Bild" in web.client.post("/projects/Film/references", files=files).text


def test_upload_too_large_refused_before_reading(tmp_path, clock):
    settings = make_settings(tmp_path, reapi_api_key=SecretStr("sk-test"), upload_max_mb=1)
    create_project(settings, "Film")
    with signed_in(create_app(settings, clock, reapi_client=FakeClient(), mcp=FakeMcp())) as client:
        big = png_bytes() + b"x" * (1024 * 1024)
        response = client.post("/projects/Film/references", files=[("files", ("big.png", big, "image/png"))])
    assert response.status_code == 413
    assert sorted(p.name for p in (settings.base_dir / "Film" / "References").iterdir()) == []


def test_upload_never_overwrites_a_name_taken_meanwhile(web, monkeypatch):
    from visuai_atelier import fileops

    original = (web.project / "References" / "sheet.png").read_bytes()
    real_free_name = fileops.free_name
    calls = []

    def stale_free_name(folder, stem, extension):
        calls.append(stem)
        if len(calls) == 1:
            return folder / "sheet.png"  # another upload took this name after the check
        return real_free_name(folder, stem, extension)

    monkeypatch.setattr(fileops, "free_name", stale_free_name)
    web.client.post("/projects/Film/references", files=[("files", ("sheet.png", png_bytes(color="blue"), "image/png"))])
    assert (web.project / "References" / "sheet.png").read_bytes() == original
    assert (web.project / "References" / "sheet-2.png").is_file()


def test_reference_picker_includes_subfolders(web):
    nested = web.project / "Images" / "Shots" / "S01"
    nested.mkdir(parents=True)
    (nested / "frame.png").write_bytes(png_bytes())
    assert 'value="Images/Shots/S01/frame.png"' in web.client.get("/projects/Film/generate").text


def test_estimate_uses_matching_tier_while_sizes_change(web):
    # A form whose size choice belongs to another aspect ratio still gets a price.
    response = web.client.post("/projects/Film/estimate", data=form(aspect="1:1", tier="Full HD"))
    assert "$0.010" in response.text
    [(model, payload)] = web.mcp.estimates
    assert payload["size"] == "1024x1024"


def test_balance_fetched_once_for_parallel_requests(web):
    import threading

    def slow_balance():
        web.mcp.balance_calls += 1
        time.sleep(0.2)
        return 19921

    web.mcp.get_balance = slow_balance
    threads = [threading.Thread(target=web.client.get, args=("/balance",), daemon=True) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)
    assert web.mcp.balance_calls == 1



def test_job_page_offers_recheck_and_route_runs_it(web):
    web.reapi.download_error = ReapiError(0, message="reset")
    job_id = generate(web)
    assert wait_final(web.app, job_id)["status"] == "failed"
    page = web.client.get(f"/jobs/{job_id}").text
    assert f'action="/jobs/{job_id}/recheck"' in page
    web.reapi.download_error = None
    response = web.client.post(f"/jobs/{job_id}/recheck", follow_redirects=False)
    assert response.status_code == 303
    assert wait_final(web.app, job_id)["status"] == "completed"
    assert len(web.reapi.submits) == 1


def test_recheck_route_refuses_completed_job(web):
    job_id = generate(web)
    wait_final(web.app, job_id)
    assert web.client.post(f"/jobs/{job_id}/recheck").status_code == 409
    assert web.client.post("/jobs/nope/recheck").status_code == 404


def test_jobs_page_lists_history(web):
    job_id = generate(web, prompt="F1 at the harbour, morning")
    wait_final(web.app, job_id)
    page = web.client.get("/projects/Film/jobs")
    assert page.status_code == 200
    assert f"/jobs/{job_id}" in page.text and "F1 at the harbour, morning" in page.text
    assert "/projects/Film/jobs" in web.client.get("/").text
    assert web.client.get("/projects/Nope/jobs").status_code == 404


def test_costs_page_counts_jobs_with_unknown_cost(web):
    with web.app.state.db.connect() as conn:
        conn.execute(
            """INSERT INTO jobs (id, client_token, project, family, variant, model_id, channel, prompt, references_json,
                   options_json, aspect, tier, target_width, target_height, count, status, estimated_credits, created_at)
               VALUES ('u1', 'u1', 'Film', 'gpt-image-2.6', 'sunburst', 'gpt-image-2.6-sunburst', 'standard', 'p', '[]',
                   '{}', '16:9', 'Full HD', 1920, 1080, 1, 'unknown', 10, '2026-12-17T10:00:00+00:00')"""
        )
    page = web.client.get("/projects/Film/costs").text
    assert 'class="unknown-cost"' in page
    assert re.search(r'class="unknown-cost"[^<]*>[^<]*\b1\b', page)


# --- job list, cost cards, job page --------------------------------------------------------


def insert_job(web, job_id: str, created: str, credits: int | None = None, status: str = "completed",
               project: str = "Film", estimated: int | None = None) -> None:
    with web.app.state.db.connect() as conn:
        conn.execute(
            """INSERT INTO jobs (id, client_token, project, family, variant, model_id, channel, prompt, references_json,
                   options_json, aspect, tier, target_width, target_height, count, status, credits, estimated_credits,
                   created_at)
               VALUES (?, ?, ?, 'gpt-image-2.6', 'sunburst', 'gpt-image-2.6-sunburst', 'standard', 'p', '[]', '{}',
                   '16:9', 'Full HD', 1920, 1080, 1, ?, ?, ?, ?)""",
            (job_id, job_id, project, status, credits, estimated, created),
        )


def text_of(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def cost_cards(page: str) -> list[str]:
    return [text_of(card) for card in re.findall(r'<section class="card cost-card">(.*?)</section>', page, re.S)]


def test_cost_cards(web):
    insert_job(web, "today", "2026-12-17T08:00:00+00:00", credits=10)
    insert_job(web, "ten-days", "2026-12-07T08:00:00+00:00", credits=20)
    insert_job(web, "forty-days", "2026-11-07T08:00:00+00:00", credits=40)
    insert_job(web, "no-cost", "2026-12-17T09:00:00+00:00", status="unknown", estimated=5)
    insert_job(web, "other", "2026-12-17T09:00:00+00:00", credits=100, project="Other")
    summary = generate_module.costs_summary(web.app.state.db, "Film", web.clock())
    assert summary == {"today": 10, "days30": 30, "total": 70}
    page = web.client.get("/projects/Film/costs").text
    assert cost_cards(page) == ["Today (UTC) 10 credits $0.010", "Last 30 days 30 credits $0.030",
                                "All time 70 credits $0.070"]
    assert page.index("cost-card") < page.index('<tr class="cost">')  # above the table


def test_cost_cards_count_whole_utc_days(web):
    insert_job(web, "midnight", "2026-12-17T00:00:00+00:00", credits=1)
    insert_job(web, "before-midnight", "2026-12-16T23:59:59.999999+00:00", credits=2)
    insert_job(web, "first-of-30", "2026-11-18T00:00:00+00:00", credits=4)
    insert_job(web, "day-31", "2026-11-17T23:59:59+00:00", credits=8)
    db = web.app.state.db
    assert generate_module.costs_summary(db, "Film", web.clock()) == {"today": 1, "days30": 7, "total": 15}
    web.clock.advance(hours=11, minutes=59, seconds=59)  # 23:59:59 the same day
    assert generate_module.costs_summary(db, "Film", web.clock()) == {"today": 1, "days30": 7, "total": 15}
    web.clock.advance(seconds=1)
    assert generate_module.costs_summary(db, "Film", web.clock()) == {"today": 0, "days30": 3, "total": 15}


def test_cost_cards_without_jobs(web):
    assert cost_cards(web.client.get("/projects/Film/costs").text) == [
        "Today (UTC) 0 credits $0.000", "Last 30 days 0 credits $0.000", "All time 0 credits $0.000"]


@pytest.mark.parametrize("lang,labels", [("de", ["Heute (UTC)", "Letzte 30 Tage", "Gesamt"]),
                                         ("tr", ["Bugün (UTC)", "Son 30 gün", "Tümü"])])
def test_cost_cards_translated(web, lang, labels):
    web.client.post("/language", data={"lang": lang})
    cards = cost_cards(web.client.get("/projects/Film/costs").text)
    assert [card.split(" 0 ")[0] for card in cards] == labels


JOB_ROW = re.compile(r'<a class="job-row" href="/jobs/([^"]+)">')


def queued_job(web, prompt: str = "p") -> str:
    return web.app.state.jobs.create_job(
        JobRequest("Film", "gpt-image-2.6", "sunburst", "standard", prompt, [], "16:9", "Full HD"), f"tok-{prompt}")


def test_job_list_refreshes_only_while_running(web):
    page = web.client.get("/projects/Film/jobs").text
    assert "No jobs yet." in page and "every 3s" not in page
    queued = queued_job(web, "waiting job")
    web.clock.advance(minutes=5)
    done = wait_final(web.app, generate(web, prompt="finished job"))["id"]

    page = web.client.get("/projects/Film/jobs").text
    assert JOB_ROW.findall(page) == [queued, done]  # the running job first, although older
    assert ('<div id="job-list" class="job-list" hx-get="/projects/Film/jobs?part=list" hx-trigger="every 3s" '
            'hx-swap="outerHTML">') in page
    part = web.client.get("/projects/Film/jobs?part=list")
    assert part.status_code == 200
    assert part.text.lstrip().startswith('<div id="job-list"') and 'class="topbar"' not in part.text
    assert 'hx-trigger="every 3s"' in part.text and JOB_ROW.findall(part.text) == [queued, done]

    with web.app.state.db.connect() as conn:
        conn.execute("UPDATE jobs SET status = 'failed' WHERE id = ?", (queued,))
    part = web.client.get("/projects/Film/jobs?part=list").text
    assert part.lstrip().startswith('<div id="job-list" class="job-list">')
    assert "hx-trigger" not in part and "hx-get" not in part
    assert JOB_ROW.findall(part) == [done, queued]  # newest first
    assert "every 3s" not in web.client.get("/projects/Film/jobs").text
    assert web.client.get("/projects/Nope/jobs?part=list").status_code == 404


def job_row(page: str, job_id: str) -> str:
    return re.search(rf'<a class="job-row" href="/jobs/{job_id}">(.*?)</a>', page, re.S).group(1)


def test_job_rows_show_status_time_model_count_prompt_and_credits(web):
    done = wait_final(web.app, generate(web, prompt="F1 at the harbour, " + "long " * 60))["id"]
    queued = queued_job(web, "waiting job")
    insert_job(web, "lost", "2026-12-16T08:30:00+00:00", status="unknown", estimated=7)
    page = web.client.get("/projects/Film/jobs").text

    row = job_row(page, done)
    assert '<span class="status-chip status-completed">Done</span>' in row
    assert '<time class="job-time mono" datetime="2026-12-17T12:00:00+00:00">2026-12-17 12:00</time>' in row
    assert '<span class="job-model mono">gpt-image-2.6-sunburst</span>' in row
    assert '<span class="job-count">1 image</span>' in row
    assert "F1 at the harbour, long" in row and len(text_of(row)) < 250  # only the start of the prompt
    assert '<span class="job-credits">10 credits</span>' in row

    assert '<span class="status-chip status-queued">Queued</span>' in job_row(page, queued)
    lost = job_row(page, "lost")
    assert '<span class="status-chip status-unknown">Outcome unknown</span>' in lost
    assert '<span class="job-credits muted" title="Estimate">~7 credits</span>' in lost


def test_job_rows_count_images(web):
    queued = web.app.state.jobs.create_job(
        JobRequest("Film", "gpt-image-2.6", "sunburst", "standard", "p", [], "16:9", "Full HD", count=3), "tok-3")
    assert '<span class="job-count">3 images</span>' in job_row(web.client.get("/projects/Film/jobs").text, queued)
    web.client.post("/language", data={"lang": "de"})
    assert '<span class="job-count">3 Bilder</span>' in job_row(web.client.get("/projects/Film/jobs").text, queued)


def job_chips(page: str) -> list[str]:
    chips = re.search(r'<div class="job-chips">(.*?)</div>', page, re.S).group(1)
    return [text_of(chip) for chip in re.split(r'(?=<span class="chip">)', chips) if chip.strip()]


def test_job_page_shows_settings_chips_and_references(web):
    prompt = "F1 at the harbour.\nImage 1 is the sheet & more"
    job = wait_final(web.app, generate(web, prompt=prompt, references=["References/sheet.png"]))
    page = web.client.get(f"/jobs/{job['id']}").text

    head = re.search(r'<header class="job-head">(.*?)</header>', page, re.S).group(1)
    assert '<span class="status-chip status-completed">Done</span>' in head
    assert "gpt-image-2.6-sunburst" in head and "2026-12-17 12:00 UTC" in head
    assert "10 credits · $0.010" in text_of(head)

    assert '<p id="job-prompt" class="prompt">F1 at the harbour.\nImage 1 is the sheet &amp; more</p>' in page
    assert re.search(r'<button type="button" class="btn" data-copy="job-prompt" data-copied="Prompt copied\." '
                     r'data-copy-selected="[^"]+">[^<]*Copy</button>', page)
    assert f"/static/job.js?v={__version__}" in page

    assert job_chips(page) == ["Aspect ratio: 16:9", "Full HD 1920 × 1080", "Images 1", "Channel standard",
                               "Quality max", "Complexity high"]

    refs = re.search(r'<div class="job-refs">(.*?)</div>', page, re.S).group(1)
    link = re.search(r'<a [^>]*data-lightbox[^>]*>', refs).group(0)
    assert f'data-lightbox="refs-{job["id"]}"' in link
    assert 'href="/files/Film/References/sheet.png"' in link and 'data-src="/files/Film/References/sheet.png"' in link
    assert 'data-details="/projects/Film/details?path=References/sheet.png&amp;from=job"' in link
    assert "data-delete" not in refs
    assert '<span class="badge">1</span>' in refs
    assert page.index('class="job-refs"') > page.index('class="job-chips"')


def test_job_page_marks_a_missing_reference(web):
    job = wait_final(web.app, generate(web, references=["References/sheet.png"]))
    (web.project / "References" / "sheet.png").unlink()
    refs = re.search(r'<div class="job-refs">(.*?)</div>', web.client.get(f"/jobs/{job['id']}").text, re.S).group(1)
    assert "data-lightbox" not in refs and "/thumbs/" not in refs
    assert 'title="References/sheet.png"' in refs and "missing" in refs


def test_job_page_shows_progress_while_running(web):
    job_id = web.app.state.jobs.create_job(
        JobRequest("Film", "gpt-image-2.6", "sunburst", "standard", "p", [], "16:9", "Full HD", count=3,
                   estimated_credits=30), "tok-3")
    with web.app.state.db.connect() as conn:
        conn.execute("UPDATE jobs SET status = 'downloading' WHERE id = ?", (job_id,))
        conn.execute(
            """INSERT INTO results (id, job_id, idx, original_path, inbox_path, meta_path, width, height, status,
                   created_at)
               VALUES ('r1', ?, 1, '_original/x_1.png', 'Inbox/x_1.png', '_meta/x_1.json', 32, 18, 'inbox',
                   '2026-12-17T12:01:00+00:00')""",
            (job_id,),
        )
    status = web.client.get(f"/jobs/{job_id}/status").text
    head = re.search(r'<header class="job-head">(.*?)</header>', status, re.S).group(1)
    assert '<span class="status-chip status-downloading">Downloading</span>' in head
    assert '<span class="job-progress mono">1 / 3</span>' in head
    assert "Estimate ~30 credits · $0.030" in text_of(head)
    assert f'data-status="/jobs/{job_id}/status"' in status
    with web.app.state.db.connect() as conn:
        conn.execute("UPDATE jobs SET status = 'completed', credits = 20 WHERE id = ?", (job_id,))
    head = re.search(r'<header class="job-head">(.*?)</header>', web.client.get(f"/jobs/{job_id}/status").text,
                     re.S).group(1)
    assert "job-progress" not in head and "20 credits · $0.020" in text_of(head)


def test_job_page_texts_translated(web):
    job_id = queued_job(web, "waiting job")
    web.client.post("/language", data={"lang": "de"})
    page = web.client.get(f"/jobs/{job_id}").text
    assert ">Kopieren</button>" in page and 'data-copied="Prompt kopiert."' in page
    assert "Seitenverhältnis: 16:9" in " ".join(job_chips(page))


# --- reference order --------------------------------------------------------------------

HIDDEN_REF = re.compile(r'<input type="hidden" name="references" value="([^"]*)">')
NUMBER = re.compile(r'class="ref-number"[^>]*>(\d+)<')


def test_selected_references_keep_their_order_after_an_error(web):
    (web.project / "References" / "b.png").write_bytes(png_bytes(color="blue"))
    refs = ["References/b.png", "References/sheet.png"]
    response = web.client.post("/projects/Film/generate", data=form(prompt="   ", references=refs))
    assert response.status_code == 400
    assert [value for value in HIDDEN_REF.findall(response.text) if value] == refs
    assert NUMBER.findall(response.text) == ["1", "2"]
    assert re.search(r'<span id="reference-count"[^>]*>2/16<', response.text)


def test_job_keeps_the_submitted_reference_order(web):
    (web.project / "References" / "b.png").write_bytes(png_bytes(color="blue"))
    refs = ["References/b.png", "References/sheet.png"]
    job = wait_final(web.app, generate(web, references=refs))
    assert job["references"] == refs


def test_reference_picker_has_no_named_checkboxes(web):
    page = web.client.get("/projects/Film/generate").text
    assert not re.search(r'<input type="checkbox"[^>]*name="references"', page)
    assert 'class="ref-pick" value="References/sheet.png"' in page
    assert 'id="selected-references"' in page and 'id="ref-tile-template"' in page
    assert re.search(r'<span id="reference-count"[^>]*>0/16<', page)


def test_odd_reference_paths_round_trip(web):
    odd = "References/F1 face #2 & ü.png"
    (web.project / odd).write_bytes(png_bytes())
    response = web.client.post("/projects/Film/generate", data=form(prompt="   ", references=[odd]))
    assert '<input type="hidden" name="references" value="References/F1 face #2 &amp; ü.png">' in response.text
    job = wait_final(web.app, generate(web, references=[odd]))
    assert job["references"] == [odd]


@pytest.mark.parametrize("lang,expected", [("de", "Bild 1, Bild 2"), ("tr", "görsel 1, görsel 2"),
                                           ("en", "image 1, image 2")])
def test_reference_order_hint_translated(web, lang, expected):
    web.client.post("/language", data={"lang": lang})
    page = web.client.get("/projects/Film/generate").text
    assert expected in re.search(r'<textarea name="prompt"[^>]*>', page).group(0)


def test_generate_page_loads_its_script_outside_swapped_part(web):
    page = web.client.get("/projects/Film/generate").text
    script = page.index(f'<script src="/static/generate.js?v={__version__}" defer></script>')
    assert page.count('id="generate-main"') == 1
    # the script sits after the swapped part, so an htmx swap never loads it twice
    main = page.index('<div id="generate-main">')
    assert main < page.index("</form>", main) < script
    assert re.search(r'<textarea name="prompt"[^>]*data-autogrow', page)


def test_selected_reference_tiles_have_no_arrow_buttons(web):
    (web.project / "References" / "b.png").write_bytes(png_bytes(color="blue"))
    refs = ["References/b.png", "References/sheet.png"]
    page = web.client.post("/projects/Film/generate", data=form(prompt="   ", references=refs)).text
    tiles = re.findall(r'<div class="ref-tile"[^>]*>', page)
    assert len(tiles) == 3  # two selected and the template for new ones
    # reordering is by holding and dragging (mouse or finger) or the arrow keys on a focused tile
    assert all('tabindex="0"' in tile and "draggable" not in tile for tile in tiles)
    assert 'data-action="left"' not in page and 'data-action="right"' not in page
    assert "◀" not in page and "▶" not in page
    assert page.count('data-action="remove"') == 3 and page.count('data-action="first"') == 3


# --- job card and library ------------------------------------------------------------------


def test_card_has_two_chip_rows_and_the_button_last(web):
    page = main_part(web.client.get("/projects/Film/generate").text)
    assert page.index('id="model-row"') < page.index('name="prompt"') < page.index('id="selected-references"') \
        < page.index('id="image-row"') < page.index('type="submit"')


def test_model_fields_returns_both_rows(web):
    r = web.client.get("/projects/Film/model-fields", params={"provider": "google", "model": "nano-banana-3"})
    assert r.text.lstrip().startswith('<div id="model-row"') and 'id="image-row" hx-swap-oob="true"' in r.text
    assert 'name="thinking_level"' in r.text and 'name="quality"' not in r.text


def test_radios_carry_labels(web):
    page = model_fields(web, provider="openai", model="gpt-image-2.6:sunburst", channel="standard")
    radios = re.findall(r'<input type="radio"[^>]*>', page)
    assert radios and all('data-label="' in radio for radio in radios)
    assert radio_values(page, "aspect") == ["16:9", "9:16", "4:3", "3:4", "1:1", "21:9"]
    assert radio_values(page, "tier") == ["HD", "Full HD", "QHD", "4K UHD"]
    assert re.search(r'name="tier" value="Full HD" data-label="Full HD"', page)


def test_count_grid_stops_at_the_model_maximum(web, monkeypatch):
    assert radio_values(model_fields(web), "count") == [str(n) for n in range(1, 11)]
    use_small_model(monkeypatch)
    page = model_fields(web, provider="test", model="test-small", count="5")
    assert radio_values(page, "count") == ["1", "2"]
    assert checked(page, "count") == "2"


def library_part(web, **params) -> str:
    response = web.client.get("/projects/Film/library", params=params)
    assert response.status_code == 200
    return response.text


def library_paths(html: str) -> list[str]:
    return re.findall(r'<label class="tile pick" data-path="([^"]*)"', html)


def test_library_tabs_and_tiles(web):
    (web.project / "Images" / "Shots").mkdir()
    (web.project / "Images" / "Shots" / "frame.png").write_bytes(png_bytes())
    page = web.client.get("/projects/Film/generate").text
    library = page[page.index('<aside class="library'):page.index("</aside>")]
    seg = re.search(r'<div class="seg"[^>]*>(.*?)</div>', library, re.S).group(1)
    assert re.search(r'References\s*<span class="mono">2</span>', seg)
    assert re.search(r'Recent\s*<span class="mono">2</span>', seg)
    assert checked(library, "library-view") == "refs"
    tile = re.search(r'<label class="tile pick"[^>]*data-path="References/sheet.png"[^>]*>', library).group(0)
    assert 'data-folder="References"' in tile and 'data-name="sheet.png"' in tile
    assert ('<span class="tile-caption"><span class="tile-name">frame</span>'
            '<span class="tile-folder"><span class="visually-hidden">, </span>Images/Shots · png</span></span>') in library
    assert library_paths(library) == ["References/sheet.png", "Images/Shots/frame.png"]
    assert library.count('class="ref-badge"') == 2 and library.count("data-lightbox=") == 2
    assert re.search(r'<input type="search" id="library-search" name="q" value=""', library)
    assert 'type="file" name="files" multiple' in library
    assert radio_values(library, "library-folder") == ["", "References", "Images/Shots"]
    assert radio_values(library, "library-sort") == ["newest", "oldest", "name", "name_desc"]
    assert radio_values(library, "library-size") == ["25", "50", "100"]
    assert checked(library, "library-sort") == "newest" and checked(library, "library-size") == "50"
    recent = library_part(web, view="recent")
    assert checked(recent, "library-view") == "recent"
    assert set(library_paths(recent)) == {"References/sheet.png", "Images/Shots/frame.png"}


# --- library pages, sorting and filter ------------------------------------------------------------


def test_library_shows_a_folder_made_outside_the_atelier(web):
    (web.project / "Assets").mkdir()
    (web.project / "Assets" / "logo.png").write_bytes(png_bytes())
    library = library_part(web)
    assert "Assets/logo.png" in library_paths(library)
    assert "Assets" in radio_values(library, "library-folder")
    assert library_paths(library_part(web, folder="Assets")) == ["Assets/logo.png"]


def test_library_shows_only_the_folders_chosen_in_the_settings(web):
    (web.project / "Assets").mkdir()
    (web.project / "Assets" / "logo.png").write_bytes(png_bytes())
    web.app.state.db.set_setting("ui.library_folders", ["Assets"])
    library = library_part(web)
    assert library_paths(library) == ["Assets/logo.png"]
    assert radio_values(library, "library-folder") == ["", "Assets"]


def test_library_route_returns_only_the_library(web):
    html = library_part(web)
    assert html.lstrip().startswith('<aside class="library card"') and html.rstrip().endswith("</aside>")
    assert 'data-url="/projects/Film/library"' in html and 'data-page="1"' in html
    assert library_paths(html) == ["References/sheet.png"]
    assert "<html" not in html


def test_library_route_needs_a_known_project(web):
    assert web.client.get("/projects/Nope/library").status_code == 404


def add_references(web, count: int, start: float = 1000.0) -> None:
    for index in range(count):
        path = web.project / "References" / f"r{index:02d}.png"
        path.write_bytes(png_bytes())
        os.utime(path, (start + index, start + index))


def test_library_pages_with_the_chosen_size(web):
    add_references(web, 30)
    first = library_part(web, size="25")
    assert len(library_paths(first)) == 25 and "1–25 of 31" in first
    assert '<button type="button" data-page="2">2</button>' in first
    second = library_part(web, page="2")
    assert len(library_paths(second)) == 6 and "26–31 of 31" in second and 'data-page="2"' in second
    assert web.app.state.db.get_setting("ui.page_size") == 25
    assert checked(second, "library-size") == "25"
    assert len(library_paths(library_part(web, page="99"))) == 6


def test_library_sorts_and_keeps_the_sort(web):
    for name, mtime in (("b.png", 300), ("a.png", 100), ("c.png", 200)):
        path = web.project / "References" / name
        path.write_bytes(png_bytes())
        os.utime(path, (mtime, mtime))
    os.utime(web.project / "References" / "sheet.png", (50, 50))
    assert library_paths(library_part(web, sort="name")) == [
        "References/a.png", "References/b.png", "References/c.png", "References/sheet.png"]
    assert web.app.state.db.get_setting("ui.library_sort") == "name"
    html = library_part(web)
    assert checked(html, "library-sort") == "name" and library_paths(html)[0] == "References/a.png"
    assert library_paths(library_part(web, sort="oldest"))[0] == "References/sheet.png"


def test_library_recent_ignores_the_sort(web):
    for name, mtime in (("b.png", 300), ("a.png", 100)):
        path = web.project / "Images" / name
        path.write_bytes(png_bytes())
        os.utime(path, (mtime, mtime))
    os.utime(web.project / "References" / "sheet.png", (50, 50))
    html = library_part(web, view="recent", sort="name")
    assert library_paths(html) == ["Images/b.png", "Images/a.png", "References/sheet.png"]
    assert re.search(r'<div class="chip sort-chip" data-chip="library-sort" hidden>', html)
    assert not re.search(r'data-chip="library-sort" hidden', library_part(web, view="refs"))


def test_library_filter_folder_and_no_match(web):
    (web.project / "Images" / "Shots").mkdir()
    (web.project / "Images" / "Shots" / "frame.png").write_bytes(png_bytes())
    found = library_part(web, q="FRAME")
    assert library_paths(found) == ["Images/Shots/frame.png"]
    assert 'id="library-search" name="q" value="FRAME"' in found
    assert library_paths(library_part(web, q="shots")) == ["Images/Shots/frame.png"]
    in_folder = library_part(web, folder="Images/Shots")
    assert library_paths(in_folder) == ["Images/Shots/frame.png"] and checked(in_folder, "library-folder") == "Images/Shots"
    unknown = library_part(web, folder="Nope")
    assert checked(unknown, "library-folder") == "" and len(library_paths(unknown)) == 2
    none = library_part(web, q="zzz")
    assert library_paths(none) == [] and '<p class="library-none">' in none and "library-empty" not in none


def test_library_empty_view_says_so(web):
    (web.project / "References" / "sheet.png").unlink()
    html = library_part(web)
    assert '<p class="library-empty">' in html and "library-none" not in html


def test_library_ignores_nonsense_parameters(web):
    html = library_part(web, view="x", page="abc", size="7", sort="x", folder="../..")
    assert checked(html, "library-view") == "refs" and checked(html, "library-sort") == "newest"
    assert checked(html, "library-size") == "50" and checked(html, "library-folder") == ""
    assert library_paths(html) == ["References/sheet.png"]
    assert web.app.state.db.get_setting("ui.page_size") is None
    assert web.app.state.db.get_setting("ui.library_sort") is None


def test_selected_references_render_in_order(web):
    (web.project / "References" / "b.png").write_bytes(png_bytes(color="blue"))
    response = web.client.post("/projects/Film/generate",
                               data=form(prompt="   ", references=["References/b.png", "References/sheet.png"]))
    assert response.status_code == 400
    row = response.text[response.text.index('id="selected-references"'):response.text.index('id="ref-tile-template"')]
    assert re.findall(r'<div class="ref-tile"[^>]*data-path="([^"]*)"', row) == ["References/b.png",
                                                                               "References/sheet.png"]
    assert NUMBER.findall(row) == ["1", "2"]
    badges = dict(re.findall(r'data-path="([^"]*)"[^>]*>\s*<input type="checkbox"[^>]*>\s*'
                             r'<span class="ref-badge">(\d*)</span>', response.text))
    assert badges == {"References/b.png": "1", "References/sheet.png": "2"}


def test_page_loads_generate_js_not_references_js(web):
    page = web.client.get("/projects/Film/generate").text
    assert f'<script src="/static/generate.js?v={__version__}" defer></script>' in page
    assert "references.js" not in page
    assert web.client.get("/static/generate.js").status_code == 200
    assert web.client.get("/static/references.js").status_code == 404


def test_form_sends_without_javascript(web):
    page = web.client.get("/projects/Film/generate").text
    form_tag = re.search(r'<form class="job-card"[^>]*>', page).group(0)
    assert 'method="post"' in form_tag and 'action="/projects/Film/generate"' in form_tag
    card = page[page.index('<form class="job-card"'):page.index("</form>", page.index('<form class="job-card"'))]
    assert re.search(r'<button type="submit" class="btn btn-primary"', card)
    for name in ("provider", "model", "channel", "aspect", "tier", "count", "quality", "complexity"):
        assert checked(card, name), name


def test_model_fields_keep_the_button_disabled_without_key(client, settings):
    create_project(settings, "Film")
    fields = client.get("/projects/Film/model-fields").text
    assert re.search(r'<button type="submit"[^>]*\bdisabled', fields)


def test_page_has_the_texts_for_its_script(web):
    web.client.post("/language", data={"lang": "de"})
    page = web.client.get("/projects/Film/generate").text
    texts = json.loads(re.search(r'<script type="application/json" id="generate-texts">(.*?)</script>', page,
                                 re.S).group(1))
    assert texts["started"] == "Auftrag gestartet" and texts["undo"] == "Rückgängig"
    assert "References/" in texts["drop"]


# --- model choice: provider → model → channel ---------------------------------------------


def model_fields(web, **params) -> str:
    response = web.client.get("/projects/Film/model-fields", params=params)
    assert response.status_code == 200, response.text
    return response.text


def tier_labels(page: str) -> dict[str, str]:
    """Text of each size radio's label, tags removed and spaces collapsed."""
    found = re.findall(r'<input type="radio" name="tier" value="([^"]*)"[^>]*>(.*?)</label>', page, re.S)
    return {tier: " ".join(re.sub(r"<[^>]+>", " ", label).split()) for tier, label in found}


def test_generate_page_offers_provider_model_channel(web):
    page = web.client.get("/projects/Film/generate").text
    assert radio_values(page, "provider") == ["openai", "google", "bytedance", "minimax", "alibaba", "kuaishou"]
    assert checked(page, "provider") == "openai"
    assert ">OpenAI<" in page
    assert radio_values(page, "model") == ["gpt-image-2.6:sunburst", "gpt-image-2.6:flare", "gpt-image-2.5:sunburst",
                                             "gpt-image-2.5:flare", "gpt-image-2"]
    assert ">GPT Image 2.5 Flare<" in page
    assert radio_values(page, "channel") == ["standard", "adobe", "official"]
    assert "up to 16 references" in page
    assert 'name="variant"' not in page


def test_model_fields_follow_the_model(web):
    response = web.client.get("/projects/Film/model-fields", params={
        "provider": "openai", "model": "gpt-image-2.5:flare", "channel": "standard", "quality": "max",
        "complexity": "high"})
    assert checked(response.text, "quality") == "max"
    assert 'name="complexity"' not in response.text
    page = model_fields(web, provider="openai", model="gpt-image-2", channel="standard")
    assert 'name="quality"' not in page
    assert radio_values(page, "channel") == ["standard", "adobe", "official", "beta"]
    page = model_fields(web, provider="openai", model="gpt-image-2", channel="adobe", quality="max")
    assert checked(page, "quality") == "high"


def test_model_fields_keep_size_and_count(web):
    page = model_fields(web, provider="openai", model="gpt-image-2", channel="standard", aspect="9:16",
                        tier="QHD", count="3")
    assert checked(page, "aspect") == "9:16"
    assert checked(page, "tier") == "QHD"
    assert checked(page, "count") == "3"


def test_model_fields_request_carries_no_prompt(web):
    page = web.client.get("/projects/Film/generate").text
    for name in ("provider", "model", "channel", "aspect"):
        tags = re.findall(rf'<input type="radio" name="{name}"[^>]*>', page)
        assert tags and all('hx-include="#model-row, #image-row"' in tag for tag in tags)
        assert all('hx-get="/projects/Film/model-fields"' in tag for tag in tags)
    fields = model_fields(web)
    assert fields.lstrip().startswith('<div id="model-row"')
    assert 'name="prompt"' not in fields


def test_single_channel_model_has_no_channel_choice(web, monkeypatch):
    use_small_model(monkeypatch)
    page = model_fields(web, provider="test", model="test-small", channel="adobe")
    assert 'type="radio" name="channel"' not in page
    assert '<input type="hidden" name="channel" value="standard">' in page
    assert 'data-max-references="2"' in page
    assert radio_values(page, "style") == ["plain", "fancy"]


def test_gpt2_standard_count_three_sends_three_tasks(web):
    job = wait_final(web.app, generate(web, model="gpt-image-2", channel="standard", count="3", quality="max",
                                       complexity="high"))
    assert job["status"] == "completed"
    assert job["model_id"] == "gpt-image-2"
    assert len(web.reapi.submits) == 3
    for payload in web.reapi.submits:
        assert payload["size"] == "16:9" and payload["resolution"] == "2k"
        assert not {"quality", "complexity", "n"} & set(payload)
    assert len(job["results"]) == 3


NEW_MODELS = [
    ("alibaba", "qwen-image-3.0:pro", "qwen-image-3.0-pro"),
    ("alibaba", "qwen-image-3.0", "qwen-image-3.0"),
    ("alibaba", "qwen-image-2.1", "qwen-image-2.1"),
    ("alibaba", "qwen-image-2", "qwen-image-2"),
    ("alibaba", "wan2.7-image:pro", "wan2.7-image-pro"),
    ("alibaba", "wan2.7-image", "wan2.7-image"),
    ("alibaba", "z-image-pro", "z-image-pro"),
    ("alibaba", "z-image", "z-image"),
    ("kuaishou", "kling-image-4-0", "kling-image-4-0"),
]


@pytest.mark.parametrize("provider,model,model_id", NEW_MODELS)
def test_new_models_send_their_payload(web, provider, model, model_id):
    choice = resolve_choice(provider, model, "")
    job = wait_final(web.app, generate(web, provider=provider, model=model, channel=choice.channel,
                                       aspect="16:9", tier="Full HD", quality="", complexity=""))
    assert job["status"] == "completed", job
    assert len(web.reapi.submits) == 1
    payload = web.reapi.submits[0]
    assert payload["model"] == model_id
    if model_id == "kling-image-4-0":
        assert payload["contents"][0]["text"] == "F1 at the harbour"
    else:
        assert payload["prompt"] == "F1 at the harbour"


def test_switching_to_z_image_with_references_blocks_generate(web):
    t = Translator().t
    fields = model_fields(web, provider="alibaba", model="z-image")
    row = re.search(r'<div id="model-row"[^>]*>', fields, re.S).group(0)
    assert 'data-max-references="0"' in row
    assert (re.search(r'data-over-references-text="([^"]*)"', row).group(1)
            == t("en", "generate.over_no_references", extra="{extra}"))
    response = web.client.post("/projects/Film/generate", data=form(
        provider="alibaba", model="z-image", channel=resolve_choice("alibaba", "z-image", "").channel,
        quality="", complexity="", references=["References/sheet.png"]))
    assert response.status_code == 400
    assert t("en", "error.no_references") in response.text
    assert web.reapi.submits == []


@pytest.mark.parametrize("overrides", [{"model": "midjourney"}, {"model": "gpt-image-2", "channel": "cheap"}])
def test_unknown_model_or_channel_refused(web, overrides):
    response = web.client.post("/projects/Film/generate", data=form(**overrides))
    assert response.status_code == 400
    assert "Unknown model or channel" in response.text
    assert web.reapi.submits == []


def test_setting_not_allowed_for_the_model_refused(web):
    response = web.client.post("/projects/Film/generate", data=form(model="gpt-image-2", channel="adobe", quality="max"))
    assert response.status_code == 400
    assert "This setting is not allowed: quality" in response.text
    assert web.reapi.submits == []


def test_old_remembered_settings_open_the_default_model(web):
    web.app.state.db.set_setting("ui.last_generation", {
        "variant": "flare", "channel": "adobe", "aspect": "9:16", "tier": "QHD", "quality": "max",
        "complexity": "high", "count": "2"})
    response = web.client.get("/projects/Film/generate")
    assert response.status_code == 200
    page = response.text
    assert checked(page, "model") == "gpt-image-2.6:sunburst"
    assert checked(page, "channel") == "adobe"
    assert checked(page, "aspect") == "9:16"


def test_generate_remembers_the_model_choice(web):
    wait_final(web.app, generate(web, model="gpt-image-2", channel="official", quality="medium"))
    page = web.client.get("/projects/Film/generate").text
    assert checked(page, "model") == "gpt-image-2"
    assert checked(page, "channel") == "official"
    assert checked(page, "quality") == "medium"


def test_estimate_follows_the_model(web):
    response = web.client.post("/projects/Film/estimate", data=form(model="gpt-image-2", channel="standard",
                                                                    count="2"))
    assert [model for model, _ in web.mcp.estimates] == ["gpt-image-2", "gpt-image-2"]
    assert "20" in response.text


def test_estimate_prices_what_the_new_model_fields_will_show(web):
    # A form that still holds the previous model's settings: quality "max" is in the form although
    # GPT Image 2 Adobe shows "high".
    response = web.client.post("/projects/Film/estimate", data=form(model="gpt-image-2", channel="adobe",
                                                                    quality="max"))
    [(model, payload)] = web.mcp.estimates
    assert model == "gpt-image-2-adobe" and payload["quality"] == "high"
    assert "Price unknown" not in response.text


def test_price_refreshes_after_model_change(web):
    # The image row with the price comes along with every model change and loads its price itself.
    fields = model_fields(web, provider="google", model="nano-banana-3")
    image_row = fields[fields.index('<div id="image-row" hx-swap-oob="true"'):]
    assert "load" in re.search(r'<div id="price"[^>]*>', image_row).group(0)


def test_every_model_setting_has_a_label_and_known_hint():
    from visuai_atelier.models import get_adapter
    from visuai_atelier.models.catalog import PROVIDERS

    catalog = json.loads(CATALOG.read_text("utf-8"))
    settings = set()
    for provider in PROVIDERS:
        for model in provider.models:
            adapter = get_adapter(model.family)
            for channel in adapter.channels:
                settings |= set(adapter.capabilities(model.variant, channel).settings)
    assert settings and not sorted(s.name for s in settings if f"generate.{s.name}" not in catalog)
    assert not sorted(s.hint for s in settings if s.hint and s.hint not in catalog)


@pytest.mark.parametrize("lang,label", [("de", "Anbieter"), ("tr", "Sağlayıcı"), ("en", "Provider")])
def test_provider_label_translated(web, lang, label):
    web.client.post("/language", data={"lang": lang})
    assert label in web.client.get("/projects/Film/generate").text


# --- the model's limits in the browser ------------------------------------------------------


def test_generate_page_has_limit_notes(web):
    page = web.client.get("/projects/Film/generate").text
    assert re.search(r'<p id="reference-over"[^>]*\bhidden', page)
    assert re.search(r'<p id="prompt-over"[^>]*\bhidden', page)
    fields = re.search(r'<div id="model-row"[^>]*>', page, re.S).group(0)
    assert 'data-max-prompt="32000"' in fields and 'data-max-references="16"' in fields
    assert "{extra}" in re.search(r'data-over-references-text="([^"]*)"', fields).group(1)
    assert re.search(r'<span id="prompt-count"[^>]*>0 / 32\u202f000<', page)


def test_prompt_line_breaks_count_once(web, monkeypatch):
    # The browser counts a line break as one character; a form sends it as CR LF.
    use_small_model(monkeypatch)
    prompt = "ab\r\n" * 13 + "a"  # 40 characters with LF, 53 with CR LF; the model takes 40
    job = wait_final(web.app, generate(web, provider="test", model="test-small", channel="standard",
                                       style="plain", prompt=prompt))
    assert job["status"] == "completed"
    assert web.reapi.submits[0]["prompt"] == "ab\n" * 13 + "a"



def test_generate_button_sits_under_the_prompt(web):
    page = main_part(web.client.get("/projects/Film/generate").text)
    prompt = page.index('<textarea name="prompt"')
    assert prompt < page.index('id="prompt-over"') < page.index('id="selected-references"')
    row = page.index('<div id="image-row"')
    assert row < page.index('<div id="price"') < page.index('<button type="submit"', row)


def test_prompt_field_has_no_maxlength(web):
    # maxlength would cut a pasted prompt silently; the note under the prompt and the server say it instead.
    page = web.client.get("/projects/Film/generate").text
    assert "maxlength" not in re.search(r'<textarea name="prompt"[^>]*>', page).group(0)
    assert "maxlength" not in (Path(__file__).parents[1] / "src/visuai_atelier/web/static/generate.js").read_text()


def test_model_without_references_shows_its_own_texts(web, monkeypatch):
    use_no_reference_model(monkeypatch)
    t = Translator().t
    fields = model_fields(web, provider="test", model="test-norefs")
    row = re.search(r'<div id="model-row"[^>]*>', fields, re.S).group(0)
    assert 'data-max-references="0"' in row
    assert re.search(r'data-limit-text="([^"]*)"', row).group(1) == t("en", "generate.no_references")
    assert (re.search(r'data-over-references-text="([^"]*)"', row).group(1)
            == t("en", "generate.over_no_references", extra="{extra}"))
    limits = t("en", "generate.model_info_no_references", count=2, prompt=40)
    assert re.search(r'<div class="chip-panel is-end" id="limits-panel"[^>]*><p class="chip-note mono">([^<]*)</p>',
                     fields).group(1) == limits
    assert "up to 0 references" not in fields
    page = web.client.post("/projects/Film/generate", data=form(provider="test", model="test-norefs",
                                                                 channel="standard", prompt="   ")).text
    assert re.search(r'<p class="library-full" hidden>([^<]*)</p>', page).group(1) == t("en", "generate.no_references")


def test_model_with_one_reference_uses_the_singular(web):
    fields = model_fields(web, provider="alibaba", model="qwen-image-2")
    row = re.search(r'<div id="model-row"[^>]*>', fields, re.S).group(0)
    assert 'data-max-references="1"' in row
    assert (re.search(r'data-limit-text="([^"]*)"', row).group(1)
            == "At most 1 reference. Remove it to choose another.")
    assert (re.search(r'data-over-references-text="([^"]*)"', row).group(1)
            == "This model takes at most 1 reference. Remove {extra}.")
    assert "up to 1 reference · up to 10 images · prompt up to 800 characters" in fields
    (web.project / "References" / "second.png").write_bytes(png_bytes())
    response = web.client.post("/projects/Film/generate", data=form(
        provider="alibaba", model="qwen-image-2", channel="standard", quality="", complexity="",
        references=["References/sheet.png", "References/second.png"]))
    assert response.status_code == 400
    page = response.text
    assert "Choose at most 1 reference." in page
    assert (re.search(r'<p class="library-full" hidden>([^<]*)</p>', page).group(1)
            == "At most 1 reference. Remove it to choose another.")
    texts = json.loads(re.search(r'<script type="application/json" id="generate-texts">(.*?)</script>', page,
                                 re.S).group(1))
    assert texts["notSelectedOne"] == "{count} not selected: this model takes at most 1 reference."
    assert "1 references" not in page
    assert web.reapi.submits == []


@pytest.mark.parametrize("lang,info,error", [
    ("de", "bis 1 Referenz · bis 10 Bilder", "Höchstens 1 Referenz auswählen."),
    ("tr", "en fazla 1 referans · en fazla 10 görsel", "En fazla 1 referans seçin.")])
def test_one_reference_texts_translated(web, lang, info, error):
    web.client.post("/language", data={"lang": lang})
    assert info in model_fields(web, provider="alibaba", model="qwen-image-2")
    assert Translator().t(lang, "error.too_many_references_one") == error


def test_reference_row_hint_names_a_model_without_references(web):
    def strip_classes(page: str) -> list[str]:
        return re.search(r'<div class="(ref-strip[^"]*)">', page).group(1).split()

    page = web.client.get("/projects/Film/generate").text
    assert "no-references" not in strip_classes(page)
    web.app.state.db.set_setting("ui.last_generation", {"provider": "alibaba", "model": "z-image",
                                                        "channel": "standard"})
    page = web.client.get("/projects/Film/generate").text
    assert "no-references" in strip_classes(page)
    hint = re.search(r'<p class="ref-hint">(.*?)</p>', page, re.S).group(1)
    assert '<span class="if-none">This model takes no reference images.</span>' in hint
    script = (Path(__file__).parents[1] / "src/visuai_atelier/web/static/generate.js").read_text()
    assert 'strip.classList.toggle("no-references", max === 0)' in script


def test_no_reference_model_page_has_its_not_selected_text(web, monkeypatch):
    use_no_reference_model(monkeypatch)
    page = web.client.post("/projects/Film/generate", data=form(provider="test", model="test-norefs",
                                                                 channel="standard", prompt="   ")).text
    texts = json.loads(re.search(r'<script type="application/json" id="generate-texts">(.*?)</script>', page,
                                 re.S).group(1))
    assert texts["notSelectedNoReferences"] == Translator().t("en", "generate.not_selected_no_references",
                                                              count="{count}")
    assert texts["notSelectedNoReferences"] == "{count} not selected: this model takes no reference images."


def test_no_reference_model_refuses_selected_references(web, monkeypatch):
    use_no_reference_model(monkeypatch)
    response = web.client.post("/projects/Film/generate", data=form(
        provider="test", model="test-norefs", channel="standard", references=["References/sheet.png"]))
    assert response.status_code == 400
    assert Translator().t("en", "error.no_references") in response.text
    row = response.text[response.text.index('id="selected-references"'):response.text.index('id="ref-tile-template"')]
    assert re.findall(r'<div class="ref-tile"[^>]*data-path="([^"]*)"', row) == ["References/sheet.png"]
    assert web.reapi.submits == []


def test_setting_hint_comes_from_the_setting(web, monkeypatch):
    use_no_reference_model(monkeypatch)
    fields = model_fields(web, provider="test", model="test-norefs")
    thinking = re.search(r'id="setting-thinking_mode"[^>]*>(.*?)</div>', fields, re.S).group(1)
    assert f'<p class="chip-note">{Translator().t("en", "generate.thinking_hint")}</p>' in thinking
    style = re.search(r'id="setting-style"[^>]*>(.*?)</div>', fields, re.S).group(1)
    assert "chip-note" not in style


# --- Google, upscaled sizes ---------------------------------------------------------------


def test_google_offers_three_models(web):
    page = model_fields(web, provider="google", model="", channel="")
    assert radio_values(page, "model") == ["nano-banana-3", "nano-banana-2.1", "nano-banana-2-lite"]
    assert ">Nano Banana 2 Lite<" in page
    assert radio_values(page, "channel") == ["standard", "official"]
    assert checked(page, "thinking_level") == "high"
    assert "up to 14 references" in page
    assert "upscaled" not in page


def test_lite_marks_upscaled_sizes(web):
    page = model_fields(web, provider="google", model="nano-banana-2-lite", channel="", aspect="16:9",
                        tier="Full HD")
    assert 'type="radio" name="channel"' not in page
    assert tier_labels(page) == {"HD": "HD 1280 × 720", "Full HD": "Full HD upscaled 1920 × 1080",
                                 "QHD": "QHD upscaled 2560 × 1440", "4K UHD": "4K UHD upscaled 3840 × 2160"}


def test_aspect_radios_send_the_model(web):
    page = web.client.get("/projects/Film/generate").text
    assert 'hx-include="#model-row, #image-row"' in re.search(r'<input type="radio" name="aspect"[^>]*>', page).group(0)


def test_gpt_sizes_not_marked(web):
    assert "upscaled" not in web.client.get("/projects/Film/generate").text
    web.app.state.db.set_setting("ui.last_generation", {
        "provider": "openai", "model": "gpt-image-2", "channel": "standard", "aspect": "16:9", "tier": "4K UHD",
        "count": "1"})
    page = web.client.get("/projects/Film/generate").text
    assert checked(page, "model") == "gpt-image-2"
    assert "upscaled" not in page


def test_nb3_count_two_sends_two_tasks(web):
    job = wait_final(web.app, generate(web, provider="google", model="nano-banana-3", channel="standard",
                                       thinking_level="high", count="2"))
    assert job["status"] == "completed"
    assert job["model_id"] == "nano-banana-3"
    assert len(web.reapi.submits) == 2
    for payload in web.reapi.submits:
        assert (payload["aspect_ratio"], payload["resolution"], payload["thinking_level"],
                payload["output_format"]) == ("16:9", "2k", "high", "png")
    assert len(job["results"]) == 2


def test_estimate_sums_google_tasks(web):
    response = web.client.post("/projects/Film/estimate", data=form(provider="google", model="nano-banana-2.1",
                                                                    channel="standard", count="3"))
    assert [model for model, _ in web.mcp.estimates] == ["nano-banana-2.1"] * 3
    assert "30" in response.text


@pytest.mark.parametrize("lang,label", [("de", "hochgerechnet"), ("tr", "büyütülmüş")])
def test_upscaled_label_translated(web, lang, label):
    web.client.post("/language", data={"lang": lang})
    assert label in model_fields(web, provider="google", model="nano-banana-2-lite", aspect="16:9")


# --- ByteDance Seedream, MiniMax H3 -------------------------------------------------------

SEEDREAM_MODELS = ["doubao-seedream-5-5", "doubao-seedream-5-0-pro", "doubao-seedream-5-0-flash",
                   "doubao-seedream-5-0-lite"]


def test_bytedance_offers_four_models(web):
    page = model_fields(web, provider="bytedance", model="", channel="")
    assert radio_values(page, "model") == SEEDREAM_MODELS
    assert ">Seedream 5.0 Flash<" in page
    assert 'type="radio" name="channel"' not in page
    assert '<input type="hidden" name="channel" value="standard">' in page
    assert "up to 10 references" in page
    lite = model_fields(web, provider="bytedance", model="doubao-seedream-5-0-lite", channel="")
    assert 'data-max-references="14"' in lite and 'data-max-prompt="4000"' in lite


def test_minimax_offers_two_models(web):
    page = model_fields(web, provider="minimax", model="", channel="")
    assert radio_values(page, "model") == ["minimax-h3-image", "minimax-h3-image:highspeed"]
    assert ">MiniMax H3 Highspeed<" in page
    assert 'type="radio" name="channel"' not in page
    assert "up to 16 references" in page


@pytest.mark.parametrize("model", ["doubao-seedream-5-0-pro", "doubao-seedream-5-0-flash"])
def test_pro_and_flash_mark_4k_uhd(web, model):
    page = model_fields(web, provider="bytedance", model=model, channel="", aspect="16:9", tier="QHD")
    assert tier_labels(page)["QHD"] == "QHD 2560 × 1440"
    assert tier_labels(page)["4K UHD"] == "4K UHD upscaled 3840 × 2160"
    assert page.count("upscaled") == 1


@pytest.mark.parametrize("provider,model", [
    ("bytedance", "doubao-seedream-5-5"), ("bytedance", "doubao-seedream-5-0-lite"),
    ("minimax", "minimax-h3-image"), ("minimax", "minimax-h3-image:highspeed")])
def test_other_new_models_mark_nothing(web, provider, model):
    page = model_fields(web, provider=provider, model=model, channel="", aspect="16:9", tier="4K UHD")
    assert checked(page, "model") == model
    assert tier_labels(page)["4K UHD"] == "4K UHD 3840 × 2160"
    assert "upscaled" not in page


def test_minimax_shows_prompt_enhancement_on(web):
    page = model_fields(web, provider="minimax", model="minimax-h3-image", channel="")
    assert radio_values(page, "prompt_enhancement") == ["on", "off"]
    assert checked(page, "prompt_enhancement") == "on"
    assert "Prompt enhancement" in page
    assert 'name="prompt_enhancement"' not in model_fields(web, provider="bytedance", model="doubao-seedream-5-5")


@pytest.mark.parametrize("lang,label", [("de", "Prompt-Verbesserung"), ("tr", "Prompt iyileştirme")])
def test_prompt_enhancement_label_translated(web, lang, label):
    web.client.post("/language", data={"lang": lang})
    assert label in model_fields(web, provider="minimax", model="minimax-h3-image")


def test_minimax_three_images_one_task(web):
    web.client.post("/projects/Film/estimate", data=form(provider="minimax", model="minimax-h3-image",
                                                         channel="standard", count="3", prompt_enhancement="off"))
    [(model, payload)] = web.mcp.estimates
    assert model == "minimax-h3-image"
    assert payload["n"] == 3 and payload["disable_prompt_enhanced"] is True


def test_seedream_three_images_three_tasks(web):
    response = web.client.post("/projects/Film/estimate", data=form(provider="bytedance",
                                                                    model="doubao-seedream-5-0-flash",
                                                                    channel="standard", count="3"))
    assert [model for model, _ in web.mcp.estimates] == ["doubao-seedream-5-0-flash"] * 3
    assert "30" in response.text


def test_foreign_setting_ignored_after_switch(web):
    response = web.client.post("/projects/Film/estimate", data=form(provider="bytedance", model="doubao-seedream-5-5",
                                                                    channel="standard", prompt_enhancement="off"))
    assert response.status_code == 200
    [(model, payload)] = web.mcp.estimates
    assert model == "doubao-seedream-5-5"
    assert "disable_prompt_enhanced" not in payload
    assert "Price unknown" not in response.text


@pytest.mark.parametrize("lang,hint", [
    ("en", "“off” keeps your prompt word for word; only without reference images."),
    ("de", "„off“ übernimmt den Prompt wörtlich; nur ohne Referenzbilder."),
    ("tr", "“off” promptu aynen kullanır; yalnızca referans görsel olmadan.")])
def test_prompt_enhancement_hint_shown(web, lang, hint):
    web.client.post("/language", data={"lang": lang})
    assert hint in model_fields(web, provider="minimax", model="minimax-h3-image")
    assert hint not in model_fields(web, provider="bytedance", model="doubao-seedream-5-5")


def test_minimax_enhancement_off_with_references_refused(web):
    web.client.post("/language", data={"lang": "de"})
    response = web.client.post("/projects/Film/generate", data=form(
        provider="minimax", model="minimax-h3-image", channel="standard", prompt_enhancement="off",
        references=["References/sheet.png"]))
    assert response.status_code == 400
    assert "nur ohne Referenzbilder abschalten" in response.text
    assert web.reapi.submits == []


def test_minimax_enhancement_off_with_references_has_no_price(web):
    response = web.client.post("/projects/Film/estimate", data=form(
        provider="minimax", model="minimax-h3-image", channel="standard", prompt_enhancement="off",
        references=["References/sheet.png"]))
    assert "Price unknown" in response.text
    assert web.mcp.estimates == []


def test_alibaba_prompt_enhancement_off_does_not_reach_minimax(web):
    # The model switch sends the old model's setting values along; MiniMax refuses "off" with references.
    qwen = model_fields(web, provider="alibaba", model="qwen-image-3.0", channel="")
    assert checked(qwen, "prompt_extend") == "off"
    assert "Prompt enhancement" in qwen
    minimax = model_fields(web, provider="minimax", model="minimax-h3-image", channel="", prompt_extend="off")
    assert checked(minimax, "prompt_enhancement") == "on"
    response = web.client.post("/projects/Film/estimate", data=form(
        provider="minimax", model="minimax-h3-image", channel="standard", prompt_extend="off",
        references=["References/sheet.png"]))
    assert "Price unknown" not in response.text
    [(_, payload)] = web.mcp.estimates
    assert payload["disable_prompt_enhanced"] is False


def test_minimax_job_sends_one_task(web):
    web.reapi.states = [TaskState("completed", [f"{CDN}/0.png", f"{CDN}/1.png"], 10)]
    job = wait_final(web.app, generate(web, provider="minimax", model="minimax-h3-image:highspeed",
                                       channel="standard", count="2", prompt_enhancement="on"))
    assert job["status"] == "completed"
    assert job["model_id"] == "minimax-h3-image-highspeed"
    [payload] = web.reapi.submits
    assert payload["n"] == 2 and payload["disable_prompt_enhanced"] is False


@pytest.mark.parametrize("lang,text", [("en", "1 of 3 images failed"), ("de", "1 von 3 Bildern fehlgeschlagen"),
                                       ("tr", "3 görselden 1 tanesi başarısız oldu")])
def test_partly_failed_job_translated(web, lang, text):
    blocked = ReapiError(200, 80006, "content blocked", "req_7")
    web.reapi.states = [TaskState("completed", [f"{CDN}/0.png"], 10), TaskState("failed", [], 0, blocked),
                        TaskState("completed", [f"{CDN}/2.png"], 10)]
    job_id = generate(web, provider="openai", model="gpt-image-2", channel="standard", count="3")
    assert wait_final(web.app, job_id)["status"] == "completed"
    web.client.post("/language", data={"lang": lang})
    page = web.client.get(f"/jobs/{job_id}").text
    assert text in page
    assert "80006" in page and "content blocked" in page and "req_7" in page
    if lang != "en":
        assert "images failed" not in page


def test_library_and_model_fields_ignore_numbers_too_long_or_not_decimal(web):
    long = "9" * 5000
    html = library_part(web, page=long, size=long)
    assert library_paths(html) == ["References/sheet.png"]
    for count in (long, "\u00b2"):
        assert web.client.get("/projects/Film/model-fields", params={"count": count}).status_code == 200


def test_library_stores_sort_and_size_only_when_they_change(web, monkeypatch):
    writes = []
    original = web.app.state.db.set_setting
    monkeypatch.setattr(web.app.state.db, "set_setting", lambda key, value: writes.append(key) or original(key, value))
    for _ in range(3):
        library_part(web, sort="name", size="25")
    assert sorted(writes) == ["ui.library_sort", "ui.page_size"]


def test_generate_page_has_a_handle_for_the_library_width(web):
    page = web.client.get("/projects/Film/generate").text
    main = page[page.index('<div id="generate-main">'):page.index('<aside class="library')]
    assert re.search(r'<div class="split-handle" role="separator" aria-orientation="vertical" tabindex="0" '
                     r'aria-label="Divider between Prompt and Library" title="Drag to change the width\. Double-click: default width\."'
                     r' aria-valuemin="0" aria-valuemax="100"></div>', main)


def test_generate_ignores_an_estimate_that_is_not_a_number(web):
    for estimate in ("\u00b2", "9" * 5000):
        job = wait_final(web.app, generate(web, estimated_credits=estimate))
        assert job["estimated_credits"] is None
