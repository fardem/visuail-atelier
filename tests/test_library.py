import os

from PIL import Image

from visuai_atelier import library
from visuai_atelier.library import (LibraryImage, clean_library_folders, filter_library, library_folder_names,
                                    library_folders, library_lists, recent_library, reference_library)
from visuai_atelier.projects import create_project


def add(project, rel, mtime):
    path = project / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (4, 4)).save(path, format="PNG")
    os.utime(path, (mtime, mtime))


def test_reference_library_puts_references_first(settings):
    project = create_project(settings, "Film")
    add(project, "References/a.png", 100)
    add(project, "Images/b.png", 300)
    add(project, "References/Characters/c.png", 200)
    assert [i.rel_path for i in reference_library(settings, project)] == [
        "References/Characters/c.png", "References/a.png", "Images/b.png"]


def test_reference_library_fields(settings):
    project = create_project(settings, "Film")
    add(project, "References/Characters/c.png", 200)
    [image] = reference_library(settings, project)
    assert image == LibraryImage("References/Characters/c.png", "c.png", "References/Characters", 200)


def test_reference_library_skips_hidden_and_inbox(settings):
    project = create_project(settings, "Film")
    add(project, "References/a.png", 100)
    add(project, "References/_meta/m.png", 100)
    add(project, "References/.x/h.png", 100)
    add(project, "Inbox/i.png", 100)
    assert [i.rel_path for i in reference_library(settings, project)] == ["References/a.png"]


def test_reference_library_reads_every_top_folder_but_the_inbox(settings):
    project = create_project(settings, "Film")
    add(project, "References/a.png", 100)
    add(project, "Images/b.png", 100)
    add(project, "Assets/c.png", 300)
    add(project, "Assets/Props/d.png", 400)
    add(project, "Take 10/e.png", 100)
    add(project, "Take 9/f.png", 100)
    add(project, "inbox/g.png", 100)  # any letter case, as on SMB
    add(project, "_meta/h.png", 100)
    add(project, "loose.png", 100)
    assert [i.rel_path for i in reference_library(settings, project)] == [
        "References/a.png", "Images/b.png", "Assets/Props/d.png", "Assets/c.png", "Take 9/f.png", "Take 10/e.png"]


def test_recent_library_reads_every_top_folder(settings):
    project = create_project(settings, "Film")
    add(project, "References/a.png", 100)
    add(project, "Inbox/r.png", 200)
    add(project, "Assets/c.png", 300)
    assert [i.rel_path for i in recent_library(settings, project)] == ["Assets/c.png", "Inbox/r.png", "References/a.png"]


def test_library_shows_the_chosen_folders_in_their_order(settings):
    project = create_project(settings, "Film")
    add(project, "References/a.png", 100)
    add(project, "Images/b.png", 200)
    add(project, "Assets/c.png", 300)
    add(project, "Inbox/r.png", 400)
    chosen = ["assets", "References", "Missing"]
    assert [i.rel_path for i in reference_library(settings, project, folders=chosen)] == [
        "Assets/c.png", "References/a.png"]
    assert [i.rel_path for i in recent_library(settings, project, folders=chosen)] == [
        "Inbox/r.png", "Assets/c.png", "References/a.png"]
    refs, recent = library_lists(settings, project, folders=chosen)
    assert refs == reference_library(settings, project, folders=chosen)
    assert recent == recent_library(settings, project, folders=chosen)


def test_clean_library_folders_drops_repeats_and_unusable_names():
    names = ["Assets", "assets", "", " ", "Inbox", "inbox", "_meta", "Assets/Props", "a:b", "References"]
    assert clean_library_folders(names, "Inbox") == ["Assets", "References"]


def test_library_folder_names_lists_the_folders_of_all_projects(settings):
    clip = create_project(settings, "Clip")
    film = create_project(settings, "Film")
    (clip / "Assets").mkdir()
    (film / "assets").mkdir()
    (clip / "Props").mkdir()
    (film / "Take 10").mkdir()
    (film / "Take 9").mkdir()
    assert library_folder_names(settings, []) == ["References", "Images", "Assets", "Props", "Take 9", "Take 10"]


def test_library_folder_names_puts_the_chosen_first(settings):
    project = create_project(settings, "Film")
    (project / "Props").mkdir()
    (project / "Assets").mkdir()
    assert library_folder_names(settings, ["props", "Gone", "References"]) == [
        "Props", "Gone", "References", "Images", "Assets"]


def test_reference_library_depth(settings):
    project = create_project(settings, "Film")
    add(project, "References/a/b/c/ok.png", 100)
    add(project, "References/a/b/c/d/deep.png", 100)
    assert [i.name for i in reference_library(settings, project)] == ["ok.png"]


def test_recent_library_includes_inbox_newest_first(settings):
    project = create_project(settings, "Film")
    add(project, "References/a.png", 100)
    add(project, "Images/b.png", 200)
    add(project, "Inbox/r.png", 300)
    assert [i.rel_path for i in recent_library(settings, project)] == ["Inbox/r.png", "Images/b.png", "References/a.png"]


def test_recent_library_marks_inbox_images(settings):
    project = create_project(settings, "Film")
    add(project, "Images/b.png", 200)
    add(project, "Inbox/r.png", 300)
    assert [(i.rel_path, i.in_inbox) for i in recent_library(settings, project)] == [
        ("Inbox/r.png", True), ("Images/b.png", False)]


def test_recent_library_limit(settings):
    project = create_project(settings, "Film")
    for index in range(70):
        add(project, f"Images/{index:02d}.png", 1000 + index)
    images = recent_library(settings, project)
    assert len(images) == 60 and images[0].name == "69.png"
    assert len(recent_library(settings, project, limit=5)) == 5


def test_library_folders_counts():
    images = [LibraryImage("References/Characters/c.png", "c.png", "References/Characters", 3),
              LibraryImage("References/a.png", "a.png", "References", 2),
              LibraryImage("References/Characters/d.png", "d.png", "References/Characters", 1)]
    assert library_folders(images) == [("References/Characters", 2), ("References", 1)]


def test_reference_library_sorts_within_each_group(settings):
    project = create_project(settings, "Film")
    add(project, "References/b.png", 300)
    add(project, "References/a.png", 100)
    add(project, "Images/c.png", 200)
    assert [i.rel_path for i in reference_library(settings, project, "name")] == [
        "References/a.png", "References/b.png", "Images/c.png"]
    assert [i.rel_path for i in reference_library(settings, project, "oldest")] == [
        "References/a.png", "References/b.png", "Images/c.png"]
    assert [i.rel_path for i in reference_library(settings, project, "name_desc")] == [
        "References/b.png", "References/a.png", "Images/c.png"]


def test_filter_library_by_folder_and_text():
    images = [LibraryImage("References/a.png", "a.png", "References", 1),
              LibraryImage("Images/Shots/frame.png", "frame.png", "Images/Shots", 2),
              LibraryImage("Images/Shots/Sub/x.png", "x.png", "Images/Shots/Sub", 3)]
    assert filter_library(images, "Images/Shots", "") == [images[1]]
    assert filter_library(images, "", "SHOTS") == images[1:]
    assert filter_library(images, "", "  A.PNG ") == [images[0]]
    assert filter_library(images, "References", "frame") == []
    assert filter_library(images, "", "") == images


def test_library_lists_scan_each_folder_once(settings, monkeypatch):
    project = create_project(settings, "Film")
    add(project, "References/r.png", 300)
    add(project, "Images/i.png", 200)
    add(project, "Inbox/n.png", 100)
    add(project, "Assets/a.png", 50)
    scanned = []
    original = library._scan
    monkeypatch.setattr(library, "_scan", lambda *args: scanned.append(args[2]) or original(*args))
    refs, recent = library_lists(settings, project, "name")
    assert sorted(scanned) == sorted([settings.folder_references, settings.folder_images, "Assets",
                                      settings.folder_inbox])
    monkeypatch.undo()
    assert refs == reference_library(settings, project, "name")
    assert recent == recent_library(settings, project)
