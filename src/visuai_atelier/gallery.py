"""Folder views and cached thumbnails for the gallery."""

import hashlib
import os
import re
import threading
import time
import uuid
from collections.abc import Iterable
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol

from PIL import Image, ImageOps

from .paging import Page
from .projects import RESERVED_PREFIXES, NotFound, resolve_inside

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
THUMB_MAX_EDGE = 384
THUMBS_DIRNAME = "thumbs"
USED_MARK_SECONDS = 24 * 3600
SUBFOLDER_DEPTH = 3  # levels below a top folder that listings descend


@dataclass(frozen=True)
class ImageEntry:
    name: str
    rel_path: str
    size_bytes: int
    mtime: float


@dataclass(frozen=True)
class FolderView:
    rel: str
    subfolders: list[str]
    images: list[ImageEntry]


def is_image_name(name: str) -> bool:
    return Path(name).suffix.lower() in IMAGE_EXTS


def list_folder(project_dir: Path, rel: str) -> FolderView:
    """Images (newest first) and visible subfolders of a folder inside a project."""
    root = project_dir.resolve()
    folder = resolve_inside(root, rel) if rel else root
    if not folder.is_dir():
        raise NotFound(rel)
    subfolders: list[str] = []
    images: list[ImageEntry] = []
    for entry in folder.iterdir():
        if entry.name.startswith(RESERVED_PREFIXES):
            continue
        if entry.is_dir():
            subfolders.append(entry.name)
        elif entry.is_file() and is_image_name(entry.name):
            stat = entry.stat()
            images.append(
                ImageEntry(
                    name=entry.name,
                    rel_path=entry.relative_to(root).as_posix(),
                    size_bytes=stat.st_size,
                    mtime=stat.st_mtime,
                )
            )
    subfolders.sort(key=natural_key)
    images.sort(key=lambda image: image.mtime, reverse=True)
    rel_posix = folder.relative_to(root).as_posix()
    return FolderView(rel="" if rel_posix == "." else rel_posix, subfolders=subfolders, images=images)


SORTS = ("newest", "oldest", "name", "name_desc")  # first = default


@dataclass(frozen=True)
class Section:
    rel: str  # folder relative to the project
    sub: str  # folder relative to the viewed folder ("" = the viewed folder itself)
    images: list[ImageEntry]
    total: int  # images of the section after the filter, on all pages


@dataclass(frozen=True)
class TreeView:
    rel: str
    subfolders: list[str]  # direct subfolders, to open them
    sections: list[Section]  # the viewed folder first, then the others in tree order


def natural_key(name: str) -> tuple[tuple[int, int | str], ...]:
    """Sort key without case, numbers by value: F2 before F10."""
    return tuple((1, int(part)) if part.isdecimal() else (0, part) for part in re.split(r"(\d+)", name.casefold()))


class Sortable(Protocol):
    name: str
    mtime: float


def sorted_images[T: Sortable](images: Iterable[T], sort: str) -> list[T]:
    if sort == "oldest":
        return sorted(images, key=lambda image: (image.mtime, natural_key(image.name)))
    if sort in ("name", "name_desc"):
        return sorted(images, key=lambda image: natural_key(image.name), reverse=sort == "name_desc")
    return sorted(images, key=lambda image: (-image.mtime, natural_key(image.name)))


def list_tree(project_dir: Path, rel: str, sort: str, skip: frozenset[str] = frozenset()) -> TreeView:
    """All images below a folder, one section per folder that holds images.

    Hidden folders (RESERVED_PREFIXES) and the project-relative folders in `skip` (the inbox; without case, as
    on SMB) are left out; symbolic links to folders are not followed.
    """
    top = list_folder(project_dir, rel)
    root = project_dir.resolve()
    skipped = {folder.casefold() for folder in skip}
    sections: list[Section] = []
    pending = [top.rel]
    while pending:
        current = pending.pop()
        folder = root / current if current else root
        images: list[ImageEntry] = []
        for entry in folder.iterdir():
            if entry.name.startswith(RESERVED_PREFIXES) or entry.is_symlink():
                continue
            entry_rel = entry.relative_to(root).as_posix()
            if entry.is_dir():
                if entry_rel.casefold() not in skipped:
                    pending.append(entry_rel)
            elif entry.is_file() and is_image_name(entry.name):
                stat = entry.stat()
                images.append(ImageEntry(name=entry.name, rel_path=entry_rel, size_bytes=stat.st_size,
                                         mtime=stat.st_mtime))
        if images:
            sub = current[len(top.rel) + 1:] if top.rel else current
            sections.append(Section(rel=current, sub=sub, images=sorted_images(images, sort), total=len(images)))
    # per path segment, so the sections stand in the order of folder_tree: Scenes/F10 before Scenes-B
    sections.sort(key=lambda section: (section.rel != top.rel, tuple(map(natural_key, section.rel.split("/")))))
    return TreeView(rel=top.rel, subfolders=top.subfolders, sections=sections)


def filter_sections(sections: list[Section], query: str) -> list[Section]:
    """Images whose name contains the query, without case; sections without such images are left out."""
    needle = query.strip().casefold()
    if not needle:
        return sections
    found = []
    for section in sections:
        images = [image for image in section.images if needle in image.name.casefold()]
        if images:
            found.append(Section(rel=section.rel, sub=section.sub, images=images, total=len(images)))
    return found


def page_sections(sections: list[Section], page: Page) -> list[Section]:
    """The images of one page, counted across all sections; each section keeps its total."""
    shown, offset = [], 0
    for section in sections:
        start, end = max(page.start - offset, 0), min(page.end - offset, len(section.images))
        if start < end:
            shown.append(Section(rel=section.rel, sub=section.sub, images=section.images[start:end],
                                 total=section.total))
        offset += len(section.images)
    return shown


TREE_DEPTH = 6  # folder levels below the project that the folder tree shows


@dataclass(frozen=True)
class TreeNode:
    rel: str  # folder relative to the project ("" = the project folder)
    name: str
    depth: int  # 0 for the project folder, 1 for a top folder
    image_count: int  # images directly in the folder


def folder_tree(project_dir: Path, skip: frozenset[str]) -> list[TreeNode]:
    """The project folder, then each visible folder below it in tree order (natural order per level).

    Left out with all below them: hidden folders, symbolic links and `skip` (the inbox; without case, as on SMB)."""
    root = project_dir.resolve()
    skipped = {rel.casefold() for rel in skip}
    nodes: list[TreeNode] = []

    def visit(folder: Path, rel: str, depth: int) -> None:
        subfolders: list[os.DirEntry[str]] = []
        image_count = 0
        with os.scandir(folder) as listing:
            for entry in listing:
                if entry.name.startswith(RESERVED_PREFIXES):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    subfolders.append(entry)
                elif entry.is_file(follow_symlinks=False) and is_image_name(entry.name):
                    image_count += 1
        nodes.append(TreeNode(rel=rel, name=folder.name if rel else "", depth=depth, image_count=image_count))
        if depth == TREE_DEPTH:
            return
        for entry in sorted(subfolders, key=lambda entry: natural_key(entry.name)):
            child = f"{rel}/{entry.name}" if rel else entry.name
            if child.casefold() not in skipped:
                visit(Path(entry.path), child, depth + 1)

    visit(root, "", 0)
    return nodes


def _cached(target: Path) -> bool:
    """True if the thumbnail exists; marks it as used (at most once a day) for pruning."""
    try:
        age = time.time() - target.stat().st_mtime
    except FileNotFoundError:
        return False
    if age > USED_MARK_SECONDS:
        os.utime(target)
    return True


def thumbnail(
    data_dir: Path,
    file: Path,
    max_edge: int = THUMB_MAX_EDGE,
    slots: threading.BoundedSemaphore | None = None,
) -> Path:
    """WebP thumbnail, cached by path, modification time and size of the source.

    slots limits how many thumbnails are rendered at once (memory on small machines).
    """
    stat = file.stat()
    key = hashlib.sha1(f"{file.resolve()}|{stat.st_mtime_ns}|{stat.st_size}|{max_edge}".encode()).hexdigest()
    target = data_dir / THUMBS_DIRNAME / f"{key}.webp"
    if _cached(target):
        return target
    with slots or nullcontext():
        if _cached(target):  # rendered by another request while this one waited
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_suffix(f".{uuid.uuid4().hex}.tmp")
        try:
            with Image.open(file) as source:
                img = ImageOps.exif_transpose(source)
                img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
                img.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
                img.save(partial, format="WEBP", quality=80)
            partial.replace(target)
        finally:
            partial.unlink(missing_ok=True)
    return target


def prune_thumbnails(data_dir: Path, now: datetime, days: int) -> int:
    """Delete thumbnails unused for `days` days and leftover temp files; return how many."""
    folder = data_dir / THUMBS_DIRNAME
    if not folder.is_dir():
        return 0
    unused_before = (now - timedelta(days=days)).timestamp()
    stale_before = (now - timedelta(hours=1)).timestamp()
    removed = 0
    for entry in folder.iterdir():
        if not entry.is_file():
            continue
        limit = unused_before if entry.suffix == ".webp" else stale_before if entry.suffix == ".tmp" else None
        if limit is not None and entry.stat().st_mtime < limit:
            entry.unlink(missing_ok=True)
            removed += 1
    return removed
