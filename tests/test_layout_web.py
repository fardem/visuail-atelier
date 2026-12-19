"""The page frame: top bar, phone tab bar, Jobs | Costs switch and the sign-in page."""

import re

import pytest
from fastapi.testclient import TestClient

from visuai_atelier.main import create_app
from visuai_atelier.projects import create_project
from visuai_atelier.web.deps import active_nav, static_url

from .conftest import signed_in
from .test_jobs import request


@pytest.fixture
def web_film(settings, clock):
    """A signed-in client with the project "Film" created and selected (and a second project "Other")."""
    create_project(settings, "Film")
    create_project(settings, "Other")
    with signed_in(create_app(settings, clock)) as client:
        client.post("/projects/Film/select")
        yield client


def block(html: str, pattern: str) -> str:
    found = re.search(pattern, html, re.S)
    assert found, pattern
    return found.group(0)


def add_inbox_result(client, project: str, result_id: str, status: str = "inbox") -> None:
    with client.app.state.db.connect() as conn:
        conn.execute(
            """INSERT OR IGNORE INTO jobs (id, client_token, project, family, variant, model_id, channel, prompt,
                   references_json, options_json, aspect, tier, target_width, target_height, count, status, created_at)
               VALUES (?, ?, ?, 'gpt-image-2.6', 'sunburst', 'gpt-image-2.6-sunburst', 'standard', 'p',
                   '[]', '{}', '16:9', 'Full HD', 32, 18, 1, 'completed', '2026-12-17T12:00:00+00:00')""",
            (f"job-{project}", f"tok-{project}", project),
        )
        conn.execute(
            """INSERT INTO results (id, job_id, idx, original_path, inbox_path, meta_path, width, height, status,
                   created_at)
               VALUES (?, ?, ?, '_original/a.png', 'Inbox/a.png', '_meta/a.json', 32, 18, ?,
                   '2026-12-17T12:01:00+00:00')""",
            (result_id, f"job-{project}", int(result_id[-1]), status),
        )


@pytest.mark.parametrize(
    "path, key",
    [
        ("/projects", "projects"),
        ("/projects/Film/generate", "generate"),
        ("/projects/Film/inbox", "inbox"),
        ("/projects/Film/gallery", "gallery"),
        ("/projects/Film/trash", "gallery"),
        ("/projects/Film/jobs", "jobs"),
        ("/projects/Film/costs", "jobs"),
        ("/jobs/abc", "jobs"),
        ("/settings", "settings"),
        ("/settings/reapi", "settings"),
        ("/", None),
        ("/login", None),
        ("/projects/Film/settings", None),
    ],
)
def test_active_nav(path, key):
    assert active_nav(path) == key


def test_top_bar(web_film):
    html = web_film.get("/projects/Film/gallery").text
    for part in ('href="/projects/Film/generate"', 'action="/logout"', 'href="/settings"',
                 'name="lang" value="de"', 'action="/projects/Film/select"', 'aria-current="page"'):
        assert part in html
    bar = block(html, r'<header class="topbar">.*?</header>')
    nav = block(bar, r'<nav class="nav".*?</nav>')
    assert re.findall(r'<a href="([^"]+)"', nav) == [
        "/projects", "/projects/Film/generate", "/projects/Film/inbox", "/projects/Film/gallery", "/projects/Film/jobs"]
    assert re.findall(r'<a href="([^"]+)" aria-current="page"', nav) == ["/projects/Film/gallery"]
    assert f'src="{static_url("logo.svg")}"' in bar
    assert '<span class="brand-dot">.</span>' in bar
    assert 'hx-get="/balance"' in bar


def test_project_chip_lists_projects_as_post_buttons(web_film):
    bar = block(web_film.get("/projects").text, r'<header class="topbar">.*?</header>')
    chip = block(bar, r'<div class="chip project-chip" data-chip>.*?</div>\s*</div>')
    assert 'aria-expanded="false"' in chip and "hidden" in chip
    assert '<span class="chip-value">Film</span>' in chip
    forms = re.findall(r'<form method="post" action="([^"]+)">', chip)
    assert forms == ["/projects/Film/select", "/projects/Other/select"]
    assert re.search(r'action="/projects/Film/select">\s*<button type="submit" aria-current="true">Film</button>', chip)
    assert re.search(r'action="/projects/Other/select">\s*<button type="submit">Other</button>', chip)
    assert 'href="/projects">' in chip and 'href="/projects#new">' in chip


def chip_next(html: str, project: str) -> str:
    """The page that choosing `project` in the project chip opens."""
    chip = block(html, r'<div class="chip project-chip" data-chip>.*?</div>\s*</div>')
    form = block(chip, rf'<form method="post" action="/projects/{project}/select">.*?</form>')
    return re.search(r'<input type="hidden" name="next" value="([^"]+)">', form).group(1)


@pytest.mark.parametrize("page", ["generate", "inbox", "jobs", "costs", "trash"])
def test_project_chip_keeps_the_page_kind(web_film, page):
    assert chip_next(web_film.get(f"/projects/Film/{page}").text, "Other") == f"/projects/Other/{page}"


def test_project_chip_opens_the_gallery_top_level(web_film):
    html = web_film.get("/projects/Film/gallery?path=Images").text
    assert chip_next(html, "Other") == "/projects/Other/gallery"
    response = web_film.post("/projects/Other/select", data={"next": "/projects/Other/gallery"}, follow_redirects=False)
    assert response.headers["location"] == "/projects/Other/gallery"


def test_project_chip_opens_generate_from_other_pages(web_film):
    job_id = web_film.app.state.jobs.create_job(request(), "tok-1")
    for path in ("/projects", "/settings", f"/jobs/{job_id}"):
        assert chip_next(web_film.get(path).text, "Other") == "/projects/Other/generate", path


def test_project_chip_without_project(client):
    html = client.get("/projects").text
    assert '<span class="chip-value">No project</span>' in html
    assert "/generate" not in html and "/inbox" not in html  # project pages need a project
    assert 'id="new-project"' in html  # the dialog that /projects#new opens


def test_language_chip_posts_each_language(web_film):
    web_film.post("/language", data={"lang": "de"})
    bar = block(web_film.get("/projects").text, r'<header class="topbar">.*?</header>')
    chip = block(bar, r'<div class="chip lang-chip" data-chip>.*?</form>')
    assert '<span class="chip-value">DE</span>' in chip
    assert 'action="/language"' in chip
    assert re.findall(r'name="lang" value="(\w+)"', chip) == ["en", "de", "tr"]
    assert re.search(r'name="lang" value="de" aria-current="true"', chip)
    assert 'aria-label="Sprache: Deutsch"' in chip


def test_logout_is_a_post_form(web_film):
    bar = block(web_film.get("/projects").text, r'<header class="topbar">.*?</header>')
    assert re.search(r'<form method="post" action="/logout">\s*<button type="submit" class="icon-btn"', bar)


def test_inbox_badge_counts_results(web_film):
    page = web_film.get("/projects/Film/gallery").text
    assert "inbox-count" not in page
    add_inbox_result(web_film, "Film", "r1")
    add_inbox_result(web_film, "Film", "r2", status="saved")  # no longer in the inbox
    add_inbox_result(web_film, "Other", "r3")  # another project
    page = web_film.get("/projects/Film/gallery").text
    assert re.findall(r'<span class="badge inbox-count"[^>]*>(\d+)</span>', page) == ["1", "1"]  # top bar, tab bar


def test_inbox_badge_needs_a_project(client):
    page = client.get("/projects").text
    assert "inbox-count" not in page


def test_phone_tab_bar(web_film):
    html = web_film.get("/projects/Film/inbox").text
    bar = block(html, r'<nav class="tabbar".*?</nav>')
    assert len(re.findall(r'class="tab[ "]', bar)) == 5
    assert re.findall(r'<a class="tab" href="([^"]+)"', bar) == [
        "/projects", "/projects/Film/generate", "/projects/Film/inbox", "/projects/Film/gallery"]
    assert re.search(r'<a class="tab" href="/projects/Film/inbox" aria-current="page">', bar)
    more = block(bar, r'<div class="chip-panel[^"]*"[^>]*>.*?</form>\s*</div>')
    assert re.findall(r'<a href="([^"]+)"', more) == [
        "/projects/Film/jobs", "/projects/Film/costs", "/projects/Film/trash", "/settings"]
    assert re.findall(r'name="lang" value="(\w+)"', more) == ["en", "de", "tr"]
    assert 'action="/logout"' in more


def test_more_tab_marks_its_pages(web_film):
    bar = block(web_film.get("/projects/Film/costs").text, r'<nav class="tabbar".*?</nav>')
    assert 'class="tab chip-button is-active"' in bar
    assert '<a href="/projects/Film/costs" aria-current="page">' in bar


def test_phone_tab_bar_without_project(client):
    bar = block(client.get("/projects").text, r'<nav class="tabbar".*?</nav>')
    assert re.findall(r'<a class="tab" href="([^"]+)"', bar) == ["/projects"]
    assert "/trash" not in bar and 'href="/settings"' in bar


def test_frame_is_ready_for_phones_and_messages(web_film):
    html = web_film.get("/projects").text
    assert 'content="width=device-width, initial-scale=1, viewport-fit=cover"' in html
    assert '<div id="toasts" class="toasts"' in html
    assert f'<script src="{static_url("ui.js")}" defer></script>' in html


@pytest.mark.parametrize("lang", ["en", "de", "tr"])
def test_messages_for_failed_requests_are_on_every_page(web_film, lang):
    web_film.post("/language", data={"lang": lang})
    region = block(web_film.get("/projects").text, r'<div id="toasts"[^>]*>')
    translate = web_film.app.state.translator.t
    assert f'data-request-failed="{translate(lang, "error.request_failed", status="{status}")}"' in region
    assert f'data-no-connection="{translate(lang, "error.no_connection")}"' in region


def test_jobs_and_costs_link_each_other(web_film):
    jobs = web_film.get("/projects/Film/jobs").text
    costs = web_film.get("/projects/Film/costs").text
    for page, here, other in ((jobs, "jobs", "costs"), (costs, "costs", "jobs")):
        content = page[page.index('<main class="content"'):]
        seg = block(content, r'<nav class="seg".*?</nav>')
        assert content.index('<nav class="seg"') < content.index("<h1>")
        assert f'<a href="/projects/Film/{here}" aria-current="page">' in seg
        assert f'<a href="/projects/Film/{other}">' in seg


def test_login_page_shows_logo_and_glow(anon):
    html = anon.get("/login").text
    assert static_url("logo.svg") in html and static_url("glow.svg") in html
    assert '<span class="brand-dot">.</span>' in html
    assert 'class="btn btn-primary"' in html


def test_setup_page_shows_logo_and_glow(settings, clock):
    with TestClient(create_app(settings, clock)) as fresh:
        html = fresh.get("/setup").text
    assert static_url("logo.svg") in html and static_url("glow.svg") in html
    assert 'class="btn btn-primary"' in html


def test_settings_page_is_narrow_and_others_are_wide(web_film):
    settings = web_film.get("/settings").text
    assert '<main class="content is-narrow">' in settings and '<footer class="footer muted is-narrow">' in settings
    generate = web_film.get("/projects/Film/generate").text
    assert '<main class="content">' in generate and '<footer class="footer muted">' in generate


def test_settings_cards_stand_in_two_columns(web_film):
    page = web_film.get("/settings").text
    parts = page.split('<div class="settings-column">')
    assert len(parts) == 3
    left, right = parts[1], parts[2][:parts[2].index('id="access-log"')]
    card = r'<section class="card" id="([^"]+)"'
    assert re.findall(card, left) == ["reapi", "account", "folder-template", "library-folders"]
    assert re.findall(card, right) == ["server", "handover-test"]
    assert '<section class="card wide" id="access-log">' in parts[2]
