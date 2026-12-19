import os
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from visuai_atelier import __version__, config
from visuai_atelier.config import Settings
from visuai_atelier.main import create_app

from .conftest import make_settings


def test_missing_base_dir_fails(tmp_path, monkeypatch):
    monkeypatch.delenv("BASE_DIR", raising=False)
    data = tmp_path / "data"
    data.mkdir()
    with pytest.raises(ValidationError) as err:
        Settings(_env_file=None, data_dir=data, public_base_url="https://a.example")
    assert "base_dir" in str(err.value)


def test_base_dir_must_exist(tmp_path):
    missing = tmp_path / "not-mounted"
    with pytest.raises(ValidationError) as err:
        make_settings(tmp_path, base_dir=missing)
    assert str(missing) in str(err.value)


def test_base_dir_must_be_writable(tmp_path, monkeypatch):
    monkeypatch.setattr(config.os, "access", lambda path, mode: False)
    with pytest.raises(ValidationError) as err:
        make_settings(tmp_path)
    assert "not writable" in str(err.value)


def test_public_base_url_strips_trailing_slash(tmp_path):
    settings = make_settings(tmp_path, public_base_url="https://a.example/")
    assert settings.public_base_url == "https://a.example"


def test_public_base_url_requires_http_scheme(tmp_path):
    with pytest.raises(ValidationError):
        make_settings(tmp_path, public_base_url="a.example")


def test_defaults_from_concept(tmp_path):
    settings = make_settings(tmp_path)
    assert settings.webtemp_ttl_minutes == 60
    assert settings.webtemp_dirname == "_webtemp"
    assert settings.folder_inbox == "Inbox"
    assert settings.folder_references == "References"
    assert settings.folder_images == "Images"
    assert settings.folder_original == "_original"
    assert settings.folder_meta == "_meta"
    assert settings.handover_backend == "webtemp"
    assert settings.default_language == "en"


def test_api_key_not_in_repr(tmp_path):
    settings = make_settings(tmp_path, reapi_api_key="secret123")
    assert "secret123" not in repr(settings)
    assert settings.reapi_api_key.get_secret_value() == "secret123"


def test_settings_load_from_env(tmp_path, monkeypatch):
    base = tmp_path / "b"
    data = tmp_path / "d"
    base.mkdir()
    data.mkdir()
    (base / ".visuai-atelier").touch()
    monkeypatch.setenv("BASE_DIR", str(base))
    monkeypatch.setenv("DATA_DIR", str(data))
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://env.example")
    monkeypatch.setenv("WEBTEMP_TTL_MINUTES", "15")
    settings = config.load_settings()
    assert settings.base_dir == base
    assert settings.webtemp_ttl_minutes == 15


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}


def test_version_is_semver_and_current_release():
    assert re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", __version__)
    assert __version__ == "0.12.3"


def test_changelog_has_section_for_current_version():
    changelog = (Path(__file__).parent.parent / "CHANGELOG.md").read_text("utf-8")
    assert re.search(rf"^## \[{re.escape(__version__)}\] - \d{{4}}-\d{{2}}-\d{{2}}$", changelog, re.M)


def test_pages_show_version(client):
    assert f"v{__version__}" in client.get("/").text


@pytest.mark.parametrize("dirname", ["", " ", ".", "..", "webtemp", "Film", "_a/b", "_a\\b", "../_x", "_bad:name"])
def test_webtemp_dirname_must_be_a_hidden_single_folder(tmp_path, dirname):
    # An empty or visible name would put the purge job into BASE_DIR or a project.
    with pytest.raises(ValidationError):
        make_settings(tmp_path, webtemp_dirname=dirname)


@pytest.mark.parametrize("dirname", ["_webtemp", "_public", ".webtemp"])
def test_webtemp_dirname_accepts_hidden_names(tmp_path, dirname):
    assert make_settings(tmp_path, webtemp_dirname=dirname).webtemp_dirname == dirname


def test_reapi_urls_default_to_documented_endpoints(tmp_path):
    settings = make_settings(tmp_path)
    assert settings.reapi_base_url == "https://api.reapi.ai/v1"
    assert settings.reapi_mcp_url == "https://api.reapi.ai/api/mcp"


def test_reapi_urls_from_env(tmp_path):
    settings = make_settings(tmp_path, reapi_base_url="https://proxy.example/v1/", reapi_mcp_url="https://proxy.example/mcp")
    assert settings.reapi_base_url == "https://proxy.example/v1"
    assert settings.reapi_mcp_url == "https://proxy.example/mcp"


@pytest.mark.parametrize("field", ["folder_inbox", "folder_references", "folder_images", "folder_original", "folder_meta"])
@pytest.mark.parametrize("value", ["", " ", ".", "..", "../x", "a/b", "a\\b", "x.", "x ", "a:b", "CON"])
def test_folder_names_must_be_single_safe_names(tmp_path, field, value):
    with pytest.raises(ValidationError):
        make_settings(tmp_path, **{field: value})


def test_folder_names_must_differ(tmp_path):
    with pytest.raises(ValidationError, match="differ"):
        make_settings(tmp_path, folder_images="inbox")


def test_trash_defaults(settings):
    assert settings.folder_trash == "_trash"
    assert settings.trash_days == 30


@pytest.mark.parametrize("value", ["Trash", "trash", "", "_a/b", "..", "_x.", "_a:b"])
def test_trash_folder_must_be_a_hidden_single_name(tmp_path, value):
    # A visible trash folder would show in the gallery and could be deleted into itself.
    with pytest.raises(ValidationError):
        make_settings(tmp_path, folder_trash=value)


@pytest.mark.parametrize("value", ["_papierkorb", ".trash"])
def test_trash_folder_accepts_hidden_names(tmp_path, value):
    assert make_settings(tmp_path, folder_trash=value).folder_trash == value


def test_trash_folder_must_differ_from_the_other_folders(tmp_path):
    with pytest.raises(ValidationError, match="differ"):
        make_settings(tmp_path, folder_trash="_META")


@pytest.mark.parametrize("days", [0, 3651])
def test_trash_days_within_range(tmp_path, days):
    with pytest.raises(ValidationError):
        make_settings(tmp_path, trash_days=days)


def test_hidden_folder_names_allowed(tmp_path):
    assert make_settings(tmp_path, folder_original=".original").folder_original == ".original"


def test_base_dir_marker_missing_fails(tmp_path):
    settings = make_settings(tmp_path)
    (settings.base_dir / ".visuai-atelier").unlink()
    with pytest.raises(ValidationError, match=r"\.visuai-atelier"):
        make_settings(tmp_path, _keep_marker=False)


def test_base_dir_marker_can_be_turned_off(tmp_path):
    settings = make_settings(tmp_path)
    (settings.base_dir / ".visuai-atelier").unlink()
    assert make_settings(tmp_path, base_dir_marker="", _keep_marker=False).base_dir_marker == ""


def test_maintenance_defaults(settings):
    assert settings.access_log_days == 30
    assert settings.thumb_cache_days == 30
    assert settings.thumbnail_workers == 2


@pytest.mark.parametrize("field", ["access_log_days", "thumb_cache_days", "thumbnail_workers"])
def test_maintenance_values_must_be_positive(tmp_path, field):
    with pytest.raises(ValidationError):
        make_settings(tmp_path, **{field: 0})


@pytest.mark.parametrize(("value", "mask"), [("002", 0o002), ("0022", 0o022), ("27", 0o027), ("2", 0o002)])
def test_umask_is_read_as_octal(tmp_path, value, mask):
    assert make_settings(tmp_path, umask=value).umask == mask


@pytest.mark.parametrize("value", ["8", "abc", "0o002", "1000", "-2", "0 2"])
def test_umask_must_be_octal(tmp_path, value):
    with pytest.raises(ValidationError, match="octal"):
        make_settings(tmp_path, umask=value)


def test_umask_empty_keeps_the_default(tmp_path):
    assert make_settings(tmp_path).umask is None
    assert make_settings(tmp_path, umask="").umask is None


def test_umask_from_env(tmp_path, monkeypatch):
    make_settings(tmp_path)
    monkeypatch.setenv("BASE_DIR", str(tmp_path / "base"))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://env.example")
    monkeypatch.setenv("UMASK", "002")
    assert config.load_settings().umask == 0o002


@pytest.fixture
def restore_umask():
    old = os.umask(0o022)
    yield
    os.umask(old)


def current_umask() -> int:
    mask = os.umask(0)
    os.umask(mask)
    return mask


def test_app_applies_umask(tmp_path, clock, restore_umask):
    settings = make_settings(tmp_path, umask="002")
    create_app(settings, clock)
    assert current_umask() == 0o002
    (settings.base_dir / "new.txt").write_text("x")
    (settings.base_dir / "new-folder").mkdir()
    assert (settings.base_dir / "new.txt").stat().st_mode & 0o777 == 0o664
    assert (settings.base_dir / "new-folder").stat().st_mode & 0o777 == 0o775


def test_app_keeps_umask_without_setting(tmp_path, clock, restore_umask):
    os.umask(0o027)
    create_app(make_settings(tmp_path), clock)
    assert current_umask() == 0o027


def test_pages_show_the_project_name(client):
    html = client.get("/").text
    assert html.count("Visu.AI Atelier") >= 2  # brand and footer
    assert client.get("/static/manifest.webmanifest").json()["name"] == "Visu.AI Atelier"
