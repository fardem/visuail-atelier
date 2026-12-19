"""Project cards: counts, previews and last activity of a project, kept for a minute."""

import io
import os
import shutil

import pytest
from PIL import Image

from visuai_atelier import overview
from visuai_atelier.db import Database
from visuai_atelier.main import create_app
from visuai_atelier.overview import OverviewCache, ProjectSummary, project_summary
from visuai_atelier.projects import create_project

from .conftest import make_settings, signed_in
from .test_generate_web import FakeMcp, form
from .test_inbox import add_result
from .test_jobs import FakeClient, request


def add(project, rel, mtime):
    path = project / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (4, 4)).save(path, format="PNG")
    os.utime(path, (mtime, mtime))


def png_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture
def db(settings) -> Database:
    database = Database(settings.data_dir / "atelier.db")
    database.migrate()
    return database


def test_summary_counts_and_previews(settings, db):
    project = create_project(settings, "Film")
    add(project, "References/a.png", 100)
    add(project, "References/Characters/b.png", 500)
    add(project, "Images/c.png", 300)
    add(project, "Images/Scenes/Intro/d.png", 400)
    add(project, "Images/e.png", 200)
    add(project, "Inbox/new.png", 900)
    add(project, "Images/_hidden/x.png", 900)
    add_result(db, project)
    assert project_summary(settings, db, "Film") == ProjectSummary(
        name="Film",
        image_count=5,
        inbox_count=1,
        previews=["References/Characters/b.png", "Images/Scenes/Intro/d.png", "Images/c.png", "Images/e.png"],
        last_activity=1797508800.0,  # the job of add_result, 2026-12-17 12:00 UTC
    )


def test_summary_counts_every_folder_whatever_the_library_shows(settings, db):
    project = create_project(settings, "Film")
    add(project, "References/a.png", 100)
    add(project, "Assets/b.png", 200)
    db.set_setting("ui.library_folders", ["References"])
    assert project_summary(settings, db, "Film").image_count == 2


def test_last_activity_is_the_newest_image_without_jobs(settings, db):
    project = create_project(settings, "Film")
    add(project, "Images/a.png", 100)
    add(project, "References/b.png", 250)
    assert project_summary(settings, db, "Film").last_activity == 250


def test_empty_project(settings, db):
    create_project(settings, "Film")
    assert project_summary(settings, db, "Film") == ProjectSummary("Film", 0, 0, [], None)


def test_overview_cache_and_forget(settings, db, clock):
    cache = OverviewCache(clock=clock)
    project = create_project(settings, "Film")
    add(project, "Images/a.png", 100)
    assert cache.summary(settings, db, "Film").image_count == 1
    add(project, "Images/b.png", 200)
    assert cache.summary(settings, db, "Film").image_count == 1  # from the cache
    cache.forget("Film")
    assert cache.summary(settings, db, "Film").image_count == 2
    add(project, "Images/c.png", 300)
    clock.advance(seconds=59)
    assert cache.summary(settings, db, "Film").image_count == 2
    clock.advance(seconds=2)
    assert cache.summary(settings, db, "Film").image_count == 3


def test_forget_ignores_case(settings, db, clock):
    cache = OverviewCache(clock=clock)
    project = create_project(settings, "Film")
    cache.summary(settings, db, "Film")
    add(project, "Images/a.png", 100)
    cache.forget("FILM")
    assert cache.summary(settings, db, "Film").image_count == 1


def test_forget_while_counting_is_not_lost(settings, db, clock, monkeypatch):
    cache = OverviewCache(clock=clock)
    project = create_project(settings, "Film")
    count = overview.project_summary

    def count_then_change(*args):
        summary = count(*args)
        add(project, "Images/late.png", 100)
        cache.forget("Film")
        return summary

    monkeypatch.setattr(overview, "project_summary", count_then_change)
    assert cache.summary(settings, db, "Film").image_count == 0
    monkeypatch.setattr(overview, "project_summary", count)
    assert cache.summary(settings, db, "Film").image_count == 1


# --- every change to a project's images forgets its summary ------------------------------


@pytest.fixture
def web(tmp_path, clock):
    settings = make_settings(tmp_path)
    film = create_project(settings, "Film")
    create_project(settings, "Other")
    add(film, "Images/a.png", 100)
    app = create_app(settings, clock, reapi_client=FakeClient(), mcp=FakeMcp())
    app.state.jobs.run_job = lambda job_id: None  # the job stays queued
    with signed_in(app) as client:
        client.post("/projects/Film/select")
        yield client


def summary(client, name="Film") -> ProjectSummary:
    state = client.app.state
    return state.overview.summary(state.settings, state.db, name)


def upload_to_gallery(client):
    client.post("/projects/Film/gallery/upload?path=Images", files=[("files", ("b.png", png_bytes(), "image/png"))])


def upload_reference(client):
    client.post("/projects/Film/references", files=[("files", ("b.png", png_bytes(), "image/png"))])


def delete_in_gallery(client):
    client.post("/projects/Film/gallery/delete", data={"path": "Images", "names": ["a.png"]})


def delete_in_lightbox(client):
    client.post("/projects/Film/images/delete", data={"path": "Images/a.png"}, headers={"accept": "application/json"})


def rename_in_gallery(client):
    client.post("/projects/Film/gallery/rename", data={"path": "Images", "name": "a.png", "new_name": "b"})


def start_job(client):
    client.post("/projects/Film/generate", data=form())


@pytest.mark.parametrize("change", [upload_to_gallery, upload_reference, delete_in_gallery, delete_in_lightbox,
                                    rename_in_gallery, start_job])
def test_change_forgets_the_summary(web, change):
    before = summary(web)
    change(web)
    assert summary(web) != before


def test_move_forgets_both_projects(web):
    film, other = summary(web), summary(web, "Other")
    web.post("/projects/Film/gallery/move",
             data={"path": "Images", "names": ["a.png"], "target_project": "Other", "target_path": "Images"})
    assert summary(web).image_count == film.image_count - 1
    assert summary(web, "Other").image_count == other.image_count + 1


def test_restore_from_trash_forgets_the_summary(web):
    web.post("/projects/Film/gallery/delete", data={"path": "Images", "names": ["a.png"]})
    assert summary(web).image_count == 0
    with web.app.state.db.connect() as conn:
        [trash_id] = [row["id"] for row in conn.execute("SELECT id FROM trash")]
    web.post(f"/projects/Film/trash/{trash_id}/restore")
    assert summary(web).image_count == 1


@pytest.mark.parametrize("action, data", [("save", {"target": "Images", "filename": "F1_v1.png"}), ("discard", {})])
def test_inbox_forgets_the_summary(web, action, data):
    state = web.app.state
    result_id = add_result(state.db, state.settings.base_dir / "Film")
    assert summary(web).inbox_count == 1
    web.post(f"/results/{result_id}/{action}", data=data)
    assert summary(web).inbox_count == 0


def test_stored_result_forgets_the_summary(settings, clock):
    create_project(settings, "Film")
    app = create_app(settings, clock, reapi_client=FakeClient())
    state = app.state
    state.jobs.sleep = lambda seconds: None
    job_id = state.jobs.create_job(request(), "tok-1")
    assert state.overview.summary(settings, state.db, "Film").inbox_count == 0
    state.jobs.run_job(job_id)
    assert state.overview.summary(settings, state.db, "Film").inbox_count == 1


def test_new_project_does_not_show_the_numbers_of_a_removed_one(web):
    add(web.app.state.settings.base_dir / "Other", "Images/old.png", 100)
    assert summary(web, "Other").image_count == 1
    shutil.rmtree(web.app.state.settings.base_dir / "Other")
    web.post("/projects", data={"name": "Other"})
    assert summary(web, "Other").image_count == 0
