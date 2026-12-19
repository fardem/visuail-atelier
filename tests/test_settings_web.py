"""Settings page: reAPI key and addresses, connection test, account messages, server card."""

import re
import threading

import pytest

from visuai_atelier.db import Database
from visuai_atelier.main import create_app
from visuai_atelier.projects import DEFAULT_FOLDER_TEMPLATE, create_project
from visuai_atelier.reapi.mcp import McpError
from visuai_atelier.reapi.settings import (
    DEFAULT_BASE_URL,
    DEFAULT_MCP_URL,
    ReapiConfig,
    load_reapi_config,
    save_reapi_config,
)

from .conftest import make_settings, signed_in
from .test_generate_web import FakeMcp
from .test_jobs import FakeClient, request

STORED_KEY = "sk-abcdefgh1234"
FORM = {"base_url": DEFAULT_BASE_URL, "mcp_url": DEFAULT_MCP_URL}


class ClosableClient(FakeClient):
    closed = False

    def close(self):
        self.closed = True


class ClosableMcp(FakeMcp):
    closed = False

    def close(self):
        self.closed = True


class FakeFactory:
    """Records every config it builds from; without a key it builds nothing, like build_reapi."""

    def __init__(self):
        self.configs: list[ReapiConfig] = []
        self.built: list[tuple[ClosableClient, ClosableMcp]] = []
        self.balance = 4321
        self.error = None

    def __call__(self, config):
        self.configs.append(config)
        if not config.has_key:
            return None, None
        pair = (ClosableClient(), ClosableMcp(balance=self.balance, error=self.error))
        self.built.append(pair)
        return pair


def database(settings) -> Database:
    db = Database(settings.data_dir / "atelier.db")
    db.migrate()
    return db


@pytest.fixture
def factory():
    return FakeFactory()


@pytest.fixture
def web(tmp_path, clock, factory):
    """Signed in, with STORED_KEY in the database."""
    settings = make_settings(tmp_path)
    save_reapi_config(database(settings), STORED_KEY, DEFAULT_BASE_URL, DEFAULT_MCP_URL)
    with signed_in(create_app(settings, clock, reapi_factory=factory)) as client:
        yield client


def stored(client) -> ReapiConfig:
    return load_reapi_config(client.app.state.db)


def running_jobs(client, count: int) -> None:
    create_project(client.app.state.settings, "Film")
    jobs = client.app.state.jobs
    for number in range(count):
        job_id = jobs.create_job(request(), f"tok-{number}")
        with client.app.state.db.connect() as conn:
            conn.execute("UPDATE jobs SET status = 'processing' WHERE id = ?", (job_id,))


def test_only_the_masked_key_is_shown(web):
    page = web.get("/settings").text
    assert "••••1234" in page
    assert "sk-abcdefgh" not in page
    assert '<input type="password" name="api_key" autocomplete="new-password"' in page


def test_new_key_applies_without_restart(tmp_path, clock, factory):
    with signed_in(create_app(make_settings(tmp_path), clock, reapi_factory=factory)) as client:
        assert client.app.state.jobs.client is None
        response = client.post("/settings/reapi", data={"api_key": " sk-new-key-5678 ", **FORM})
        assert response.status_code == 200
        new_client, new_mcp = factory.built[-1]
        assert client.app.state.jobs.client is new_client and client.app.state.mcp is new_mcp
        assert stored(client).api_key == "sk-new-key-5678"
        assert "Saved" in response.text
        assert "Connected: 4321 credits ($4.32)" in response.text
        assert "••••5678" in response.text and "sk-new-key" not in response.text


def test_failed_check_after_saving_keeps_the_new_key(web, factory):
    factory.error = McpError("MCP HTTP 401")
    response = web.post("/settings/reapi", data={"api_key": "sk-new-key-5678", **FORM})
    assert response.status_code == 200
    assert "Saved" in response.text and "No connection: MCP HTTP 401" in response.text
    assert stored(web).api_key == "sk-new-key-5678"
    assert web.app.state.jobs.client is factory.built[-1][0]


def test_first_key_resumes_pending_jobs(tmp_path, clock, factory):
    resumed = threading.Event()
    with signed_in(create_app(make_settings(tmp_path), clock, reapi_factory=factory)) as client:
        client.app.state.jobs.resume_pending = resumed.set
        assert client.post("/settings/reapi", data={"api_key": "sk-new-key-5678", **FORM}).status_code == 200
        assert resumed.wait(timeout=5)


def test_empty_key_field_keeps_the_key(web, factory):
    response = web.post("/settings/reapi", data={"api_key": "", **FORM, "mcp_url": "https://proxy.example.com/mcp"})
    assert response.status_code == 200
    assert stored(web) == ReapiConfig(STORED_KEY, DEFAULT_BASE_URL, "https://proxy.example.com/mcp")
    assert factory.configs[-1] == stored(web)
    assert factory.built[-1][1].balance_calls == 0  # no new key, no automatic test
    assert "Connected" not in response.text


def test_remove_key_refused_while_a_job_runs(web):
    running_jobs(web, 1)
    before = web.app.state.jobs.client
    response = web.post("/settings/reapi", data={"remove_key": "1"})
    assert response.status_code == 409
    assert "The key cannot be removed while jobs are running." in response.text
    assert stored(web).api_key == STORED_KEY
    assert web.app.state.jobs.client is before


def test_remove_key(web):
    create_project(web.app.state.settings, "Film")
    response = web.post("/settings/reapi", data={"remove_key": "1"})
    assert response.status_code == 200
    assert stored(web) == ReapiConfig("", DEFAULT_BASE_URL, DEFAULT_MCP_URL)
    assert web.app.state.jobs.client is None and web.app.state.mcp is None
    assert "No key" in response.text
    assert "Generating is not configured" in web.get("/projects/Film/generate").text


def test_remove_form_asks_first(web):
    page = web.get("/settings").text
    assert 'name="remove_key" value="1"' in page
    assert 'data-confirm="Remove the reAPI key?' in page


def test_bad_address_is_not_saved(web, factory):
    built = len(factory.configs)
    data = {"api_key": "sk-other-9999", "base_url": "http://api.reapi.ai/v1", "mcp_url": DEFAULT_MCP_URL}
    response = web.post("/settings/reapi", data=data)
    assert response.status_code == 400
    assert stored(web) == ReapiConfig(STORED_KEY, DEFAULT_BASE_URL, DEFAULT_MCP_URL)
    assert len(factory.configs) == built
    assert "The address must start with https://" in response.text
    assert 'value="http://api.reapi.ai/v1"' in response.text
    assert "sk-other" not in response.text


def test_connection_test_uses_unsaved_values(web, factory):
    before = web.app.state.jobs.client
    data = {"api_key": "sk-trial-0000", "base_url": "https://proxy.example.com/v1",
            "mcp_url": "https://proxy.example.com/mcp"}
    response = web.post("/settings/reapi/test", data=data)
    assert response.status_code == 200
    assert factory.configs[-1] == ReapiConfig("sk-trial-0000", "https://proxy.example.com/v1",
                                              "https://proxy.example.com/mcp")
    assert "Connected: 4321 credits ($4.32)" in response.text
    assert factory.built[-1][1].closed
    assert stored(web) == ReapiConfig(STORED_KEY, DEFAULT_BASE_URL, DEFAULT_MCP_URL)
    assert web.app.state.jobs.client is before
    web.post("/settings/reapi/test", data={"api_key": "", **FORM})
    assert factory.configs[-1].api_key == STORED_KEY


def test_connection_test_failure(web, factory):
    factory.error = McpError("MCP HTTP 401")
    response = web.post("/settings/reapi/test", data={"api_key": "sk-wrong-4444", **FORM})
    assert response.status_code == 200
    assert "No connection: MCP HTTP 401" in response.text
    assert "sk-wrong" not in response.text
    client, mcp = factory.built[-1]
    assert client.closed and mcp.closed


def test_connection_test_hides_a_quoted_key(web, factory):
    factory.error = McpError("MCP error 401: invalid key sk-wrong-4444")
    response = web.post("/settings/reapi/test", data={"api_key": "sk-wrong-4444", **FORM})
    assert "invalid key" in response.text and "sk-wrong" not in response.text


def test_connection_test_checks_the_addresses(web, factory):
    built = len(factory.configs)
    response = web.post("/settings/reapi/test", data={**FORM, "mcp_url": "https://192.168.1.5/mcp"})
    assert response.status_code == 200
    assert "MCP address: The address must start with https://" in response.text
    assert len(factory.configs) == built


def test_connection_test_without_key(tmp_path, clock, factory):
    with signed_in(create_app(make_settings(tmp_path), clock, reapi_factory=factory)) as client:
        response = client.post("/settings/reapi/test", data={"api_key": "", **FORM})
    assert response.status_code == 200
    assert "No key" in response.text
    assert all(not config.has_key for config in factory.configs)


def test_env_leftover_notice(tmp_path, clock, factory):
    settings = make_settings(tmp_path, reapi_api_key="sk-env-12345678")
    with signed_in(create_app(settings, clock, reapi_factory=factory)) as client:
        page = client.get("/settings").text
    assert "Still set in .env: REAPI_API_KEY." in page
    assert "sk-env" not in page


def test_running_jobs_notice(web):
    assert "still running" not in web.get("/settings").text
    running_jobs(web, 2)
    assert "2 jobs are still running." in web.get("/settings").text


def test_server_card_has_no_reapi_rows(client):
    page = client.get("/settings").text
    assert "REAPI_BASE_URL" not in page and "REAPI_MCP_URL" not in page
    assert "VERSION" in page
    assert "These values are in .env and apply after a restart." in page


def test_cards_in_order(client):
    page = client.get("/settings").text
    titles = ["reAPI", "Account", "Folder template", "Server", "Test public link", "Recent public access"]
    positions = [page.index(f"<h2>{title}</h2>") for title in titles]
    assert positions == sorted(positions)


def test_account_messages(client):
    page = client.get("/settings").text
    assert '<form method="post" action="/account/password"' in page
    assert 'action="/account/logout-all"' in page
    assert "Password changed; other devices are signed out." in client.get("/settings?account=saved").text
    wrong = client.get("/settings?account_error=account.error.password_wrong").text
    assert "The current password is wrong." in wrong
    short = client.get("/settings?account_error=account.error.password_short").text
    assert "The password needs at least 10 characters." in short


def test_unknown_account_error_is_ignored(client):
    page = client.get("/settings?account_error=login.error.invalid").text
    assert "Wrong username or password." not in page and "login.error.invalid" not in page


def template_field(page: str) -> str:
    return re.search(r'<textarea name="folders"[^>]*>(.*?)</textarea>', page, re.S).group(1)


def test_folder_template_card_shows_the_default(client):
    page = client.get("/settings").text
    assert template_field(page) == "\n".join(DEFAULT_FOLDER_TEMPLATE)
    assert 'action="/settings/folder-template"' in page


def test_save_folder_template(client):
    response = client.post("/settings/folder-template", data={"folders": "Images/A\r\n\r\nimages/a\r\nReferences/B\r\n"},
                           follow_redirects=False)
    assert response.status_code == 303
    assert client.app.state.db.get_setting("ui.folder_template") == ["Images/A", "References/B"]
    page = client.get(response.headers["location"]).text
    assert "Folder template saved." in page
    assert template_field(page) == "Images/A\nReferences/B"


def test_invalid_folder_template_names_the_line(client):
    response = client.post("/settings/folder-template", data={"folders": "Images/A\nInbox/x\n"})
    assert response.status_code == 400
    assert "Line 2: “Inbox/x” is not allowed." in response.text
    assert template_field(response.text) == "Images/A\nInbox/x\n"
    assert 'aria-invalid="true"' in response.text
    assert client.app.state.db.get_setting("ui.folder_template") is None


def library_card(page: str) -> str:
    card = page[page.index('<section class="card" id="library-folders">'):]
    return card[:card.index("</section>")]


def library_rows(page: str) -> list[tuple[str, str]]:
    return re.findall(r'<input type="checkbox" name="folders" value="([^"]+)"( checked)?>', library_card(page))


def test_library_folders_card_lists_the_folders_unticked(client, settings):
    (create_project(settings, "Film") / "Assets").mkdir()
    page = client.get("/settings").text
    assert library_rows(page) == [("References", ""), ("Images", ""), ("Assets", "")]
    assert 'action="/settings/library-folders"' in library_card(page)


def test_library_folder_arrows_stop_at_the_ends(client, settings):
    (create_project(settings, "Film") / "Assets").mkdir()
    card = library_card(client.get("/settings").text)
    assert 'data-move="-1" aria-label="Move up: References" title="Move up" disabled>' in card
    assert 'data-move="1" aria-label="Move down: References" title="Move down">' in card
    assert 'data-move="-1" aria-label="Move up: Assets" title="Move up">' in card
    assert 'data-move="1" aria-label="Move down: Assets" title="Move down" disabled>' in card


def test_save_library_folders(client, settings):
    (create_project(settings, "Film") / "Assets").mkdir()
    response = client.post("/settings/library-folders", data={"folders": ["Assets", "assets", "References", "Inbox", "_x"]},
                           follow_redirects=False)
    assert response.status_code == 303
    assert client.app.state.db.get_setting("ui.library_folders") == ["Assets", "References"]
    page = client.get(response.headers["location"]).text
    assert "Library folders saved." in page
    assert library_rows(page) == [("Assets", " checked"), ("References", " checked"), ("Images", "")]


def test_save_no_library_folders_shows_all(client, settings):
    client.app.state.db.set_setting("ui.library_folders", ["Images"])
    response = client.post("/settings/library-folders", data={}, follow_redirects=False)
    assert response.status_code == 303
    assert client.app.state.db.get_setting("ui.library_folders") == []


def test_folder_template_card_follows_the_configured_folders(tmp_path, clock):
    with signed_in(create_app(make_settings(tmp_path, folder_images="Bilder"), clock)) as client:
        shown = template_field(client.get("/settings").text)
        assert shown.splitlines()[3] == "Bilder/Startframes" and "Images/" not in shown
        response = client.post("/settings/folder-template", data={"folders": shown}, follow_redirects=False)
        assert response.status_code == 303
        assert client.app.state.db.get_setting("ui.folder_template") == shown.splitlines()
