import re
import shutil
import os

import pytest
from PIL import Image

from visuai_atelier.db import Database
from visuai_atelier.errors import UserError
from visuai_atelier.main import create_app
from visuai_atelier.projects import (
    DEFAULT_FOLDER_TEMPLATE,
    InvalidName,
    NotFound,
    create_project,
    create_subfolder,
    ensure_structure,
    folder_template,
    list_projects,
    list_unusable_folders,
    parse_folder_template,
    resolve_inside,
    validate_name,
)

from .conftest import make_settings, signed_in

STANDARD = ("Inbox", "References", "Images", "_original", "_meta")


@pytest.fixture
def db(settings) -> Database:
    database = Database(settings.data_dir / "atelier.db")
    database.migrate()
    return database


def cards(html: str) -> dict[str, str]:
    """Each project card's HTML by project name."""
    found = re.findall(r'<form method="post" action="/projects/([^"/]+)/select" class="project-card-form">(.*?)</form>',
                       html, re.S)
    assert found, "no project cards"
    return dict(found)


def test_create_project_creates_subfolders(settings):
    path = create_project(settings, "Film 01")
    assert path == settings.base_dir / "Film 01"
    for folder in STANDARD:
        assert (path / folder).is_dir()


def test_duplicate_project_rejected(settings):
    create_project(settings, "Film")
    with pytest.raises(FileExistsError):
        create_project(settings, "Film")


def test_folder_created_outside_app_is_listed(settings):
    (settings.base_dir / "From Explorer").mkdir()
    assert "From Explorer" in list_projects(settings)


def test_list_is_sorted(settings):
    for name in ("b", "A", "c"):
        (settings.base_dir / name).mkdir()
    assert list_projects(settings) == ["A", "b", "c"]


def test_list_excludes_system_dirs(settings):
    for name in ("_webtemp", ".hidden", "@eaDir", "#recycle", "Film"):
        (settings.base_dir / name).mkdir()
    (settings.base_dir / "file.txt").write_text("x")
    assert list_projects(settings) == ["Film"]


def test_ensure_structure_adds_missing_subfolders(settings):
    project = settings.base_dir / "Old"
    (project / "Images").mkdir(parents=True)
    (project / "Images" / "keep.png").write_bytes(b"data")
    ensure_structure(settings, "Old")
    for folder in STANDARD:
        assert (project / folder).is_dir()
    assert (project / "Images" / "keep.png").read_bytes() == b"data"


def test_ensure_structure_unknown_project(settings):
    with pytest.raises(NotFound):
        ensure_structure(settings, "Missing")


@pytest.mark.parametrize(
    "name",
    ["", "..", "_x", ".x", "@x", "#x", "a/b", "a\\b", "a:b", "a*b", "CON", "lpt1", "con.txt",
     "name.", "name ", " name", "x" * 65, "a\x00b", "a\tb"],
)
def test_invalid_names_rejected(name):
    with pytest.raises(InvalidName):
        validate_name(name)


@pytest.mark.parametrize("name", ["Film 01", "F1-K1", "Shots", "S01", "Projekt_ä", "x" * 64])
def test_valid_names(name):
    assert validate_name(name) == name


def test_subfolder_nested(settings):
    project = create_project(settings, "Film")
    path = create_subfolder(project, "Shots/S01")
    assert path == project / "Shots" / "S01"
    assert path.is_dir()


@pytest.mark.parametrize("rel", ["../x", "Shots//S01", "Shots/../x", "Shots/CON", "/abs"])
def test_subfolder_invalid(settings, rel):
    project = create_project(settings, "Film")
    with pytest.raises(InvalidName):
        create_subfolder(project, rel)


@pytest.mark.parametrize("rel", ["../x", "/etc/passwd", "a/../../x"])
def test_resolve_inside_rejects_escape(tmp_path, rel):
    root = tmp_path / "root"
    root.mkdir()
    with pytest.raises(NotFound):
        resolve_inside(root, rel)


def test_resolve_inside_rejects_symlink_escape(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    os.symlink(outside, root / "link")
    with pytest.raises(NotFound):
        resolve_inside(root, "link/secret.png")


def test_resolve_inside_accepts_inner_path(tmp_path):
    root = tmp_path / "root"
    (root / "a").mkdir(parents=True)
    assert resolve_inside(root, "a/b.png") == (root / "a" / "b.png").resolve()


def test_projects_page_lists_projects(client, settings):
    create_project(settings, "Film")
    response = client.get("/")
    assert response.status_code == 200
    assert "Film" in response.text


def test_create_project_via_web(client, settings):
    response = client.post("/projects", data={"name": "Film 02"}, follow_redirects=False)
    assert response.status_code == 303
    assert (settings.base_dir / "Film 02" / "Inbox").is_dir()
    assert client.app.state.db.get_setting("ui.current_project") == "Film 02"


def test_create_project_invalid_name_via_web(client, settings):
    response = client.post("/projects", data={"name": "a:b"})
    assert response.status_code == 400
    assert not (settings.base_dir / "a:b").exists()


def test_create_project_duplicate_via_web(client, settings):
    create_project(settings, "Film")
    assert client.post("/projects", data={"name": "Film"}).status_code == 409


def test_select_existing_folder_adds_missing_subfolders(client, settings):
    project = settings.base_dir / "Old"
    (project / "Images").mkdir(parents=True)
    (project / "Images" / "keep.png").write_bytes(b"data")
    response = client.post("/projects/Old/select", follow_redirects=False)
    assert response.status_code == 303
    for folder in STANDARD:
        assert (project / folder).is_dir()
    assert (project / "Images" / "keep.png").read_bytes() == b"data"


def test_select_from_header_form(client, settings):
    (settings.base_dir / "Old").mkdir()
    response = client.post("/projects/select", data={"name": "Old"}, follow_redirects=False)
    assert response.status_code == 303
    assert client.app.state.db.get_setting("ui.current_project") == "Old"


def test_select_unknown_project_404(client):
    assert client.post("/projects/Missing/select").status_code == 404


def test_select_system_folder_404(client, settings):
    (settings.base_dir / "_webtemp").mkdir(exist_ok=True)
    assert client.post("/projects/_webtemp/select").status_code == 404


def test_current_project_persists(client, settings, clock):
    create_project(settings, "Film")
    client.post("/projects/Film/select")
    with signed_in(create_app(settings, clock)) as fresh:
        assert '<span class="chip-value">Film</span>' in fresh.get("/").text


def test_create_subfolder_via_web(client, settings):
    create_project(settings, "Film")
    response = client.post("/projects/Film/folders", data={"path": "Shots/S01"}, follow_redirects=False)
    assert response.status_code == 303
    assert (settings.base_dir / "Film" / "Shots" / "S01").is_dir()


def test_create_subfolder_invalid_via_web(client, settings):
    create_project(settings, "Film")
    assert client.post("/projects/Film/folders", data={"path": "../evil"}).status_code == 400
    assert not (settings.base_dir / "evil").exists()


def test_unusable_folders_listed_with_reason(settings):
    for name in ("Film", "CON", "trailing.", "_hidden", ".git", "@eaDir", "#recycle"):
        (settings.base_dir / name).mkdir()
    (settings.base_dir / "file.txt").write_text("x")
    unusable = list_unusable_folders(settings)
    assert [name for name, _ in unusable] == ["CON", "trailing."]
    assert all(reason for _, reason in unusable)


def test_projects_page_names_unusable_folders(client, settings):
    (settings.base_dir / "Shot.").mkdir()
    page = client.get("/").text
    assert "Shot." in page


def test_start_page_without_project_shows_the_project_list(client):
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 200
    assert 'action="/projects"' in response.text


def test_start_page_opens_generate_of_the_last_project(client):
    client.post("/projects", data={"name": "Film"})
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/projects/Film/generate"


def test_start_page_falls_back_when_the_last_project_is_gone(client, settings):
    client.post("/projects", data={"name": "Film"})
    shutil.rmtree(settings.base_dir / "Film")
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 200
    assert 'action="/projects"' in response.text


def test_project_list_has_its_own_address(client):
    client.post("/projects", data={"name": "Film"})
    page = client.get("/projects")
    assert page.status_code == 200
    assert 'action="/projects"' in page.text
    assert '<a href="/projects">' in page.text


def test_new_project_opens_its_generate_page(client):
    response = client.post("/projects", data={"name": "Film"}, follow_redirects=False)
    assert response.headers["location"] == "/projects/Film/generate"


def test_project_name_with_space_redirects_quoted(client):
    client.post("/projects", data={"name": "Mein Film"})
    assert client.get("/", follow_redirects=False).headers["location"] == "/projects/Mein%20Film/generate"


def test_duplicate_project_ignores_case(settings):
    create_project(settings, "Film")
    with pytest.raises(FileExistsError):
        create_project(settings, "FILM")


# --- folder template --------------------------------------------------------------------


def test_template_defaults(db, settings):
    assert folder_template(db, settings) == list(DEFAULT_FOLDER_TEMPLATE)


def test_template_can_be_empty(db, settings):
    db.set_setting("ui.folder_template", [])
    assert folder_template(db, settings) == []


def test_template_follows_the_configured_folders(tmp_path, db):
    settings = make_settings(tmp_path, folder_images="Bilder")
    assert folder_template(db, settings) == [
        "References/Characters", "References/Locations", "References/Sheets", "Bilder/Startframes",
        "Bilder/Scenes/Intro", "Bilder/Scenes/Verse_1", "Bilder/Scenes/Chorus"]
    db.set_setting("ui.folder_template", ["Images/Shots", "Bilder/shots", "Pictures/Old", "Inbox/x", "References/Props"])
    assert folder_template(db, settings) == ["Bilder/Shots", "Pictures/Old", "References/Props"]


def test_parse_template_skips_blank_and_duplicate_lines(settings):
    assert parse_folder_template("Images/A\n\nimages/a\nReferences/B\n", settings) == ["Images/A", "References/B"]


def test_parse_template_keeps_the_first_spelling(settings):
    text = " images/Scenes/Intro \nIMAGES/scenes/Chorus/\nreferences/x"
    assert parse_folder_template(text, settings) == ["Images/Scenes/Intro", "Images/Scenes/Chorus", "References/x"]


def test_parse_template_takes_any_top_folder(settings):
    assert parse_folder_template("Assets/Characters\nassets/Props\nAssets", settings) == [
        "Assets/Characters", "Assets/Props", "Assets"]


@pytest.mark.parametrize("line", ["../x", "Images/_geheim", "Inbox/x", "inbox", "_x/y", "Images/a:b"])
def test_parse_template_refuses(settings, line):
    with pytest.raises(UserError) as refused:
        parse_folder_template(line, settings)
    assert refused.value.key == "template.error.line"
    assert refused.value.params == {"line": 1, "path": line}


def test_parse_template_counts_blank_lines(settings):
    with pytest.raises(UserError) as refused:
        parse_folder_template("Images/A\n\nImages/.x\n", settings)
    assert refused.value.params == {"line": 3, "path": "Images/.x"}


def test_create_project_with_folders(settings):
    path = create_project(settings, "Film", ["Images/Scenes/Intro", "References/Characters"])
    assert (path / "Images" / "Scenes" / "Intro").is_dir() and (path / "References" / "Characters").is_dir()


def test_new_project_with_template(client, settings):
    client.post("/projects", data={"name": "With", "template": "1"})
    for rel in DEFAULT_FOLDER_TEMPLATE:
        assert (settings.base_dir / "With" / rel).is_dir(), rel
    client.post("/projects", data={"name": "Without"})
    project = settings.base_dir / "Without"
    assert sorted(entry.name for entry in project.iterdir()) == sorted(STANDARD)
    assert not any((project / "Images").iterdir()) and not any((project / "References").iterdir())


def test_new_project_uses_the_saved_template(client, settings):
    client.app.state.db.set_setting("ui.folder_template", ["Images/Shots"])
    response = client.post("/projects", data={"name": "Film", "template": "1"}, follow_redirects=False)
    assert response.headers["location"] == "/projects/Film/generate"
    assert (settings.base_dir / "Film" / "Images" / "Shots").is_dir()
    assert not (settings.base_dir / "Film" / "Images" / "Startframes").exists()


def test_new_project_dialog(client):
    page = client.get("/projects").text
    dialog = re.search(r'<dialog id="new-project".*?</dialog>', page, re.S).group(0)
    assert 'action="/projects"' in dialog and 'name="name"' in dialog
    assert re.search(r'<input type="checkbox" name="template" value="1" checked', dialog)
    for rel in DEFAULT_FOLDER_TEMPLATE:
        assert f"<li>{rel}</li>" in dialog
    assert " open" not in dialog.split(">")[0]
    assert 'href="#new"' in page  # the main button and the empty state
    assert "/folders" not in page  # "New folder" is in the gallery


def test_refused_name_opens_the_dialog_again(client):
    response = client.post("/projects", data={"name": "a:b"})
    assert response.status_code == 400
    dialog = re.search(r'<dialog id="new-project".*?</dialog>', response.text, re.S).group(0)
    assert re.match(r'<dialog id="new-project"[^>]* open', dialog)
    assert "This name is not allowed." in dialog and 'value="a:b"' in dialog
    assert 'name="template" value="1" checked' not in dialog


# --- project cards ----------------------------------------------------------------------


def add_image(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (4, 4)).save(path, format="PNG")


def test_project_cards(client, settings):
    film = create_project(settings, "Film")
    create_project(settings, "Empty")
    add_image(film / "Images" / "a.png")
    add_image(film / "References" / "b.png")
    client.post("/projects/Film/select")
    found = cards(client.get("/projects").text)
    assert list(found) == ["Empty", "Film"]
    assert 'class="badge"' in found["Film"] and 'class="badge"' not in found["Empty"]
    assert "2 images · 0 in inbox" in found["Film"]
    assert len(re.findall(r'<img src="/thumbs/Film/', found["Film"])) == 2
    assert 'class="project-mosaic is-2"' in found["Film"]
    assert 'class="project-mosaic is-0"' in found["Empty"] and "logo.svg" in found["Empty"]
    assert "No activity yet" in found["Empty"]


def test_project_card_shows_one_image_in_the_singular(client, settings):
    add_image(create_project(settings, "Film") / "Images" / "a.png")
    assert "1 image · 0 in inbox" in cards(client.get("/projects").text)["Film"]


def test_card_selects_and_opens_generate(client, settings):
    create_project(settings, "A")
    card = cards(client.get("/projects").text)["A"]
    assert '<input type="hidden" name="next" value="/projects/A/generate">' in card
    assert re.search(r'<button type="submit" class="project-card', card)
    response = client.post("/projects/A/select", data={"next": "/projects/A/generate"}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/projects/A/generate"
    assert client.app.state.db.get_setting("ui.current_project") == "A"


def test_card_of_a_name_with_space(client, settings):
    create_project(settings, "Mein Film")
    card = cards(client.get("/projects").text)["Mein%20Film"]
    assert 'value="/projects/Mein%20Film/generate"' in card


@pytest.mark.parametrize("next_url", ["//evil.example", "https://evil.example/", "/\\evil.example", ""])
def test_select_ignores_foreign_next(client, settings, next_url):
    create_project(settings, "Film")
    response = client.post("/projects/Film/select", data={"next": next_url},
                           headers={"referer": "http://testserver/projects/Film/gallery?path=Images"},
                           follow_redirects=False)
    assert response.headers["location"] == "/projects/Film/gallery?path=Images"
    response = client.post("/projects/Film/select", data={"next": next_url}, follow_redirects=False)
    assert response.headers["location"] == "/"


def test_select_from_header_form_follows_next(client, settings):
    create_project(settings, "Film")
    response = client.post("/projects/select", data={"name": "Film", "next": "/projects/Film/inbox"},
                           follow_redirects=False)
    assert response.headers["location"] == "/projects/Film/inbox"


def test_projects_page_without_projects_shows_the_empty_state(client):
    page = client.get("/projects").text
    assert 'class="empty"' in page and "No projects yet." in page
    assert "project-card" not in page


def test_dialog_without_a_template_has_no_box(client):
    client.app.state.db.set_setting("ui.folder_template", [])
    dialog = re.search(r'<dialog id="new-project".*?</dialog>', client.get("/projects").text, re.S).group(0)
    assert 'name="template"' not in dialog and "template-list" not in dialog


def test_template_line_that_no_longer_fits_is_neither_shown_nor_created(client, settings):
    client.app.state.db.set_setting("ui.folder_template", ["Inbox/Old", "References/Props"])
    dialog = re.search(r'<dialog id="new-project".*?</dialog>', client.get("/projects").text, re.S).group(0)
    assert re.findall(r"<li>(.*?)</li>", dialog) == ["References/Props"]
    client.post("/projects", data={"name": "Film", "template": "1"})
    project = settings.base_dir / "Film"
    assert (project / "References" / "Props").is_dir()
    assert not (project / "Inbox" / "Old").exists()


def test_new_project_uses_the_configured_folders(tmp_path, clock):
    settings = make_settings(tmp_path, folder_images="Bilder")
    with signed_in(create_app(settings, clock)) as client:
        dialog = re.search(r'<dialog id="new-project".*?</dialog>', client.get("/projects").text, re.S).group(0)
        assert "<li>Bilder/Startframes</li>" in dialog and "Images/" not in dialog
        client.post("/projects", data={"name": "Film", "template": "1"})
    project = settings.base_dir / "Film"
    assert (project / "Bilder" / "Scenes" / "Intro").is_dir()
    assert not (project / "Images").exists()
