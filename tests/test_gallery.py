import os
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from PIL import Image

from visuai_atelier import gallery
from visuai_atelier.gallery import IMAGE_EXTS, list_folder, prune_thumbnails, thumbnail
from visuai_atelier.projects import NotFound, create_project


def make_image(path: Path, size=(64, 32), color="red", fmt=None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, format=fmt)
    return path


def set_mtime(path: Path, seconds: int) -> None:
    os.utime(path, (seconds, seconds))


@pytest.fixture
def project(settings) -> Path:
    return create_project(settings, "Film")


def test_image_extensions():
    assert IMAGE_EXTS == {".png", ".jpg", ".jpeg", ".webp"}


def test_lists_only_images(project):
    make_image(project / "Images" / "a.png")
    make_image(project / "Images" / "b.JPG", fmt="JPEG")
    make_image(project / "Images" / "c.webp")
    (project / "Images" / "notes.txt").write_text("x")
    view = list_folder(project, "Images")
    assert sorted(entry.name for entry in view.images) == ["a.png", "b.JPG", "c.webp"]
    assert {entry.rel_path for entry in view.images} == {"Images/a.png", "Images/b.JPG", "Images/c.webp"}


def test_newest_first(project):
    for index, name in enumerate(["old.png", "mid.png", "new.png"]):
        set_mtime(make_image(project / "Images" / name), 1_000_000 + index * 100)
    assert [entry.name for entry in list_folder(project, "Images").images] == ["new.png", "mid.png", "old.png"]


def test_subfolders_listed_without_internal_ones(project):
    view = list_folder(project, "")
    assert view.subfolders == ["Images", "Inbox", "References"]


def test_nested_subfolder(project):
    make_image(project / "Shots" / "S01" / "x.png")
    assert [entry.rel_path for entry in list_folder(project, "Shots/S01").images] == ["Shots/S01/x.png"]


def test_list_folder_rejects_escape(project):
    with pytest.raises(NotFound):
        list_folder(project, "../..")


def test_list_folder_missing(project):
    with pytest.raises(NotFound):
        list_folder(project, "Nope")


def test_thumbnail_max_edge(settings, project):
    source = make_image(project / "Images" / "wide.png", size=(2000, 1000))
    thumb = thumbnail(settings.data_dir, source)
    with Image.open(thumb) as img:
        assert img.size == (384, 192)
        assert img.format == "WEBP"


def test_thumbnail_cached(settings, project):
    source = make_image(project / "Images" / "a.png", size=(800, 800))
    first = thumbnail(settings.data_dir, source)
    stamp = first.stat().st_mtime_ns
    second = thumbnail(settings.data_dir, source)
    assert second == first
    assert second.stat().st_mtime_ns == stamp


def test_thumbnail_refreshed_when_source_changes(settings, project):
    source = make_image(project / "Images" / "a.png", size=(800, 800))
    first = thumbnail(settings.data_dir, source)
    make_image(source, size=(800, 400), color="blue")
    set_mtime(source, 2_000_000)
    assert thumbnail(settings.data_dir, source) != first


def test_gallery_page_renders(client, project):
    make_image(project / "Images" / "F1_v1.png")
    response = client.get("/projects/Film/gallery", params={"path": "Images"})
    assert response.status_code == 200
    assert "F1_v1.png" in response.text
    assert "/thumbs/Film/Images/F1_v1.png" in response.text


def test_gallery_unknown_project_404(client):
    assert client.get("/projects/Nope/gallery").status_code == 404


def test_gallery_traversal_404(client, project):
    assert client.get("/projects/Film/gallery", params={"path": "../.."}).status_code == 404


def test_file_route_serves_image(client, project):
    make_image(project / "Images" / "a.png")
    response = client.get("/files/Film/Images/a.png")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"


def test_file_route_rejects_traversal(client, settings, project):
    make_image(settings.base_dir / "secret.png")
    assert client.get("/files/Film/..%2F..%2Fsecret.png").status_code == 404
    assert client.get("/files/Film/Images/%2E%2E/%2E%2E/secret.png").status_code == 404


def test_file_route_rejects_non_image(client, project):
    (project / "Images" / "notes.txt").write_text("x")
    assert client.get("/files/Film/Images/notes.txt").status_code == 404


def test_thumb_route(client, project):
    make_image(project / "Images" / "a.png", size=(1000, 500))
    response = client.get("/thumbs/Film/Images/a.png")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/webp"


def test_thumb_route_broken_image_404(client, project):
    (project / "Images" / "broken.png").write_bytes(b"not an image")
    assert client.get("/thumbs/Film/Images/broken.png").status_code == 404


def test_thumbnail_hit_marks_old_thumbnail_as_used(settings, project):
    source = make_image(project / "Images" / "a.png")
    thumb = thumbnail(settings.data_dir, source)
    set_mtime(thumb, int(time.time()) - 3 * 86400)
    thumbnail(settings.data_dir, source)
    assert time.time() - thumb.stat().st_mtime < 60


def test_prune_thumbnails_removes_unused(settings, project):
    now = datetime.now(UTC)
    old = thumbnail(settings.data_dir, make_image(project / "Images" / "old.png"))
    young = thumbnail(settings.data_dir, make_image(project / "Images" / "young.png"))
    stale_tmp = settings.data_dir / "thumbs" / "x.1234.tmp"
    stale_tmp.write_bytes(b"half")
    set_mtime(old, int((now - timedelta(days=31)).timestamp()))
    set_mtime(stale_tmp, int((now - timedelta(hours=2)).timestamp()))
    assert prune_thumbnails(settings.data_dir, now, days=30) == 2
    assert not old.exists() and not stale_tmp.exists()
    assert young.exists()


def test_prune_thumbnails_without_cache_folder(settings):
    assert prune_thumbnails(settings.data_dir, datetime.now(UTC), days=30) == 0


def test_same_thumbnail_rendered_twice_at_once(settings, project, monkeypatch):
    source = make_image(project / "Images" / "a.png")
    barrier = threading.Barrier(2, timeout=5)
    save = Image.Image.save

    def save_together(self, fp, *args, **kwargs):
        barrier.wait()  # both threads write their temp file at the same moment
        return save(self, fp, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "save", save_together)
    errors = []

    def render():
        try:
            thumbnail(settings.data_dir, source)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=render, daemon=True) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert errors == []


def test_thumbnail_renders_are_bounded(settings, project, monkeypatch):
    sources = [make_image(project / "Images" / f"{i}.png") for i in range(4)]
    active, peak, lock = [0], [0], threading.Lock()
    transpose = gallery.ImageOps.exif_transpose

    def slow_transpose(img, **kwargs):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        with lock:
            active[0] -= 1
        return transpose(img, **kwargs)

    monkeypatch.setattr(gallery.ImageOps, "exif_transpose", slow_transpose)
    slots = threading.BoundedSemaphore(1)
    threads = [threading.Thread(target=thumbnail, args=(settings.data_dir, s), kwargs={"slots": slots}, daemon=True)
               for s in sources]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert peak[0] == 1
    assert len(list((settings.data_dir / "thumbs").glob("*.webp"))) == 4


def test_thumb_route_huge_image_404(client, project, monkeypatch):
    make_image(project / "Images" / "huge.png", size=(64, 64))
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 100)  # 64×64 is over twice the limit: Pillow refuses it
    assert client.get("/thumbs/Film/Images/huge.png").status_code == 404


def test_file_route_download_is_an_attachment(client, project):
    make_image(project / "Images" / "F1_v1.png")
    response = client.get("/files/Film/Images/F1_v1.png", params={"download": "1"})
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["content-disposition"] == 'attachment; filename="F1_v1.png"'


def test_file_route_download_keeps_non_ascii_names(client, project):
    make_image(project / "Images" / "Öylesine 1.png")
    response = client.get("/files/Film/Images/%C3%96ylesine%201.png", params={"download": "1"})
    assert response.headers["content-disposition"] == "attachment; filename*=utf-8''%C3%96ylesine%201.png"


def test_file_route_without_download_opens_inline(client, project):
    make_image(project / "Images" / "a.png")
    assert "attachment" not in client.get("/files/Film/Images/a.png").headers.get("content-disposition", "")


def test_file_route_download_still_rejects_traversal(client, settings, project):
    make_image(settings.base_dir / "secret.png")
    assert client.get("/files/Film/..%2F..%2Fsecret.png", params={"download": "1"}).status_code == 404


def test_gallery_offers_download(client, project):
    make_image(project / "Images" / "F1_v1.png")
    html = client.get("/projects/Film/gallery", params={"path": "Images"}).text
    tools = html[html.index('<div class="tile-image">'):html.index("</figure>")]
    assert ('<a class="icon" href="/files/Film/Images/F1_v1.png?download=1" download title="Download" '
            'aria-label="Download: F1_v1.png"><svg') in tools


# --- gallery grouped by folder ---------------------------------------------------------

from visuai_atelier.gallery import SORTS, list_tree, natural_key  # noqa: E402


def tree_names(tree):
    return [(section.rel, [image.name for image in section.images]) for section in tree.sections]


def test_tree_groups_images_by_folder_current_first(project):
    make_image(project / "Images" / "i.png")
    make_image(project / "References" / "r.png")
    make_image(project / "References" / "Characters" / "c.png")
    make_image(project / "top.png")
    tree = list_tree(project, "", "name", skip=frozenset({"Inbox"}))
    assert tree_names(tree) == [("", ["top.png"]), ("Images", ["i.png"]), ("References", ["r.png"]),
                                ("References/Characters", ["c.png"])]
    assert tree.subfolders == ["Images", "Inbox", "References"]


def test_tree_skips_hidden_folders_inbox_and_empty_ones(project):
    make_image(project / "Inbox" / "new.png")
    make_image(project / "_original" / "raw.png")
    make_image(project / "_trash" / "2026-12-18" / "Images" / "gone.png")
    make_image(project / "Images" / ".cache" / "x.png")
    (project / "Images" / "Empty").mkdir()
    make_image(project / "Images" / "keep.png")
    assert tree_names(list_tree(project, "", "name", skip=frozenset({"Inbox"}))) == [("Images", ["keep.png"])]


def test_tree_of_a_subfolder_shows_paths_below_it(project):
    make_image(project / "References" / "r.png")
    make_image(project / "References" / "Characters" / "c.png")
    tree = list_tree(project, "References", "name")
    assert tree.rel == "References"
    assert [(section.rel, section.sub) for section in tree.sections] == [("References", ""),
                                                                       ("References/Characters", "Characters")]


def test_tree_sections_follow_the_order_of_the_folder_tree(project):
    for rel in ("Images/Scenes/F10", "Images/Scenes/f2", "Images/Scenes-B", "Images/Scenes/F10/Take 3",
                "Images/Scenes/F10/Take 12", "Images"):
        make_image(project / rel / "x.png")
    sections = [section.rel for section in list_tree(project, "Images", "name").sections]
    assert sections == ["Images", "Images/Scenes/f2", "Images/Scenes/F10", "Images/Scenes/F10/Take 3",
                        "Images/Scenes/F10/Take 12", "Images/Scenes-B"]
    assert sections == [node.rel for node in folder_tree(project, frozenset()) if node.rel in sections]


def test_tree_does_not_follow_symlinked_folders(project, tmp_path):
    outside = tmp_path / "outside"
    make_image(outside / "secret.png")
    (project / "Images" / "link").symlink_to(outside, target_is_directory=True)
    make_image(project / "Images" / "a.png")
    assert tree_names(list_tree(project, "Images", "name")) == [("Images", ["a.png"])]


@pytest.mark.parametrize("sort,expected", [
    ("newest", ["F10.png", "f2.png", "F1.png"]),
    ("oldest", ["F1.png", "f2.png", "F10.png"]),
    ("name", ["F1.png", "f2.png", "F10.png"]),
    ("name_desc", ["F10.png", "f2.png", "F1.png"]),
])
def test_tree_sorts_inside_each_folder(project, sort, expected):
    for index, name in enumerate(["F1.png", "f2.png", "F10.png"]):
        set_mtime(make_image(project / "Images" / name), 1_000_000 + index * 100)
    assert tree_names(list_tree(project, "Images", sort)) == [("Images", expected)]


def test_sorts_offered():
    assert SORTS == ("newest", "oldest", "name", "name_desc")


def test_unknown_sort_means_newest(project):
    for index, name in enumerate(["a.png", "b.png"]):
        set_mtime(make_image(project / "Images" / name), 1_000_000 + index * 100)
    assert tree_names(list_tree(project, "Images", "chaos")) == [("Images", ["b.png", "a.png"])]


def test_natural_key_orders_numbers_by_value():
    assert sorted(["F10_v1.png", "f2_v1.png", "F1_v10.png", "F1_v2.png"], key=natural_key) == [
        "F1_v2.png", "F1_v10.png", "f2_v1.png", "F10_v1.png"]


def test_natural_key_takes_superscript_digits_as_text():
    assert sorted(["Take 2²", "Take 2"], key=natural_key) == ["Take 2", "Take 2²"]


def test_tree_rejects_escape(project):
    with pytest.raises(NotFound):
        list_tree(project, "../..", "name")


# --- folder tree -----------------------------------------------------------------------------

from visuai_atelier.gallery import TreeNode, folder_tree  # noqa: E402


def test_folder_tree_order_and_counts(tmp_path):
    project = tmp_path / "Film"
    make_image(project / "top.png")
    make_image(project / "Images" / "a.png")
    make_image(project / "Images" / "Scenes" / "F10" / "x.png")
    make_image(project / "Images" / "Scenes" / "F10" / "y.png")
    make_image(project / "Images" / "Scenes" / "f2" / "z.png")
    make_image(project / "Images" / "_hidden.png")
    (project / "Images" / "notes.txt").write_text("x")
    (project / "References").mkdir()
    assert folder_tree(project, frozenset()) == [
        TreeNode(rel="", name="", depth=0, image_count=1),
        TreeNode(rel="Images", name="Images", depth=1, image_count=1),
        TreeNode(rel="Images/Scenes", name="Scenes", depth=2, image_count=0),
        TreeNode(rel="Images/Scenes/f2", name="f2", depth=3, image_count=1),
        TreeNode(rel="Images/Scenes/F10", name="F10", depth=3, image_count=2),
        TreeNode(rel="References", name="References", depth=1, image_count=0),
    ]


def test_folder_tree_hides_hidden_and_inbox(tmp_path):
    project = tmp_path / "Film"
    outside = tmp_path / "outside"
    make_image(outside / "secret.png")
    for hidden in ("_meta", ".cache", "@eaDir", "#recycle", "Images/_trash", "Inbox", "Inbox/Later"):
        (project / hidden).mkdir(parents=True)
    (project / "inbox").mkdir()  # on SMB the same folder as Inbox
    (project / "Images" / "link").symlink_to(outside, target_is_directory=True)
    assert [node.rel for node in folder_tree(project, frozenset({"Inbox"}))] == ["", "Images"]


def test_folder_tree_stops_at_six_levels(tmp_path):
    project = tmp_path / "Film"
    (project / "1" / "2" / "3" / "4" / "5" / "6" / "7").mkdir(parents=True)
    nodes = folder_tree(project, frozenset())
    assert [node.depth for node in nodes] == [0, 1, 2, 3, 4, 5, 6]
    assert nodes[-1].rel == "1/2/3/4/5/6"


def entries(folder, *names):
    return [gallery.ImageEntry(name=n, rel_path=f"{folder}/{n}", size_bytes=1, mtime=1.0) for n in names]


def test_filter_sections_by_name_without_case():
    sections = [gallery.Section("References", "References", entries("References", "Cat.png", "dog.png"), 2),
                gallery.Section("Images", "Images", entries("Images", "bird.png"), 1)]
    [found] = gallery.filter_sections(sections, " CAT ")
    assert (found.rel, [i.name for i in found.images], found.total) == ("References", ["Cat.png"], 1)
    assert gallery.filter_sections(sections, "") == sections
    assert gallery.filter_sections(sections, "zzz") == []


def test_page_sections_cuts_across_sections_and_keeps_totals():
    from visuai_atelier.paging import page_of
    sections = [gallery.Section("A", "A", entries("A", *[f"a{i}.png" for i in range(20)]), 20),
                gallery.Section("B", "B", entries("B", *[f"b{i}.png" for i in range(10)]), 10)]
    first = gallery.page_sections(sections, page_of(30, 1, 25))
    assert [(s.rel, len(s.images), s.total) for s in first] == [("A", 20, 20), ("B", 5, 10)]
    second = gallery.page_sections(sections, page_of(30, 2, 25))
    assert [(s.rel, len(s.images), s.total) for s in second] == [("B", 5, 10)]
    assert [i.name for i in second[0].images] == [f"b{i}.png" for i in range(5, 10)]


def test_list_tree_sets_each_section_total(project):
    for name in ("a.png", "b.png"):
        Image.new("RGB", (4, 4)).save(project / "References" / name)
    [section] = gallery.list_tree(project, "References", "name").sections
    assert section.total == 2
