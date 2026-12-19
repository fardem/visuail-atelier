"""Images of a project as the reference library of the Generate page, and the details of one image."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, UnidentifiedImageError

from .config import Settings
from .db import Database
from .fileops import image_record, is_inbox, trash_record
from .gallery import SORTS, SUBFOLDER_DEPTH, is_image_name, list_folder, natural_key, sorted_images
from .projects import (RESERVED_PREFIXES, InvalidName, NotFound, list_projects, project_dir, resolve_inside,
                       validate_name)

RECENT_LIMIT = 60
LIBRARY_FOLDERS_SETTING = "ui.library_folders"


@dataclass(frozen=True)
class LibraryImage:
    rel_path: str
    name: str
    folder: str
    mtime: float
    in_inbox: bool = False


@dataclass(frozen=True)
class ImageDetails:
    rel_path: str
    name: str
    folder: str
    width: int
    height: int
    file_format: str  # from the content: PNG, JPEG (also for Pillow's MPO), WEBP
    size_bytes: int
    mtime: float
    meta: dict[str, Any] | None
    job_id: str | None
    result_id: str | None
    result_status: str | None


def _scan(settings: Settings, project: Path, top: str) -> list[LibraryImage]:
    """Images below a top folder, subfolders down to SUBFOLDER_DEPTH, newest first."""
    found: list[LibraryImage] = []
    in_inbox = is_inbox(settings, top)

    def collect(rel: str, depth: int) -> None:
        try:
            view = list_folder(project, rel)
        except NotFound:
            return
        found.extend(LibraryImage(entry.rel_path, entry.name, view.rel, entry.mtime, in_inbox)
                     for entry in view.images)
        if depth < SUBFOLDER_DEPTH:
            for sub in view.subfolders:
                collect(f"{view.rel}/{sub}", depth + 1)

    collect(top, 0)
    return sorted(found, key=lambda image: image.mtime, reverse=True)


def clean_library_folders(names: list[str], inbox: str) -> list[str]:
    """The folder names in their order, without repeats (SMB ignores case), the inbox and names a folder cannot have."""
    usable: list[str] = []
    for name in names:
        try:
            valid = validate_name(name).casefold() != inbox.casefold()
        except InvalidName:
            valid = False
        if valid and name.casefold() not in {kept.casefold() for kept in usable}:
            usable.append(name)
    return usable


def library_folder_names(settings: Settings, chosen: list[str]) -> list[str]:
    """`chosen` in its order, then the other folders of all projects: References, Images, the rest by name. A
    chosen name takes the spelling of the projects; one that no project has stays, so it can be unticked."""
    found = {settings.folder_references.casefold(): settings.folder_references,
             settings.folder_images.casefold(): settings.folder_images}
    others: list[str] = []
    for name in list_projects(settings):
        try:
            subfolders = list_folder(project_dir(settings, name), "").subfolders
        except NotFound:
            continue
        for sub in subfolders:
            if sub.casefold() not in found and not is_inbox(settings, sub):
                found[sub.casefold()] = sub
                others.append(sub)
    first = [found.get(name.casefold(), name) for name in chosen]
    rest = [settings.folder_references, settings.folder_images, *sorted(others, key=natural_key)]
    return first + [name for name in rest if name.casefold() not in {kept.casefold() for kept in first}]


def chosen_folders(db: Database) -> list[str]:
    """The folders saved on the Settings page for the Library; [] for all."""
    saved = db.get_setting(LIBRARY_FOLDERS_SETTING)
    return [name for name in saved if isinstance(name, str)] if isinstance(saved, list) else []


def _top_folders(settings: Settings, project: Path, folders: list[str] | None) -> list[str]:
    """The project's `folders` in their order, found without case; without them References, Images, then the
    other visible folders by name, as in the gallery. Never the inbox."""
    try:
        present = [sub for sub in list_folder(project, "").subfolders if not is_inbox(settings, sub)]
    except NotFound:
        present = []
    if folders:
        spelling: dict[str, str] = {}
        for sub in present:
            spelling.setdefault(sub.casefold(), sub)
        return list(dict.fromkeys(spelling[name.casefold()] for name in folders if name.casefold() in spelling))
    first = [settings.folder_references, settings.folder_images]
    known = {top.casefold() for top in first}
    return first + [sub for sub in present if sub.casefold() not in known]


def reference_library(settings: Settings, project: Path, sort: str = SORTS[0],
                      folders: list[str] | None = None) -> list[LibraryImage]:
    """Images of the top folders in their order, sorted within each."""
    return [image for top in _top_folders(settings, project, folders)
            for image in sorted_images(_scan(settings, project, top), sort)]


def recent_library(settings: Settings, project: Path, limit: int = RECENT_LIMIT,
                   folders: list[str] | None = None) -> list[LibraryImage]:
    """The newest images of the top folders and the inbox."""
    images = [image for top in (*_top_folders(settings, project, folders), settings.folder_inbox)
              for image in _scan(settings, project, top)]
    return sorted(images, key=lambda image: image.mtime, reverse=True)[:limit]


def library_lists(settings: Settings, project: Path, sort: str = SORTS[0], limit: int = RECENT_LIMIT,
                  folders: list[str] | None = None) -> tuple[list[LibraryImage], list[LibraryImage]]:
    """reference_library and recent_library from one scan of each folder."""
    tops = [_scan(settings, project, top) for top in _top_folders(settings, project, folders)]
    inbox = _scan(settings, project, settings.folder_inbox)
    recent = sorted([image for images in tops for image in images] + inbox, key=lambda image: image.mtime,
                    reverse=True)[:limit]
    return [image for images in tops for image in sorted_images(images, sort)], recent


def filter_library(images: list[LibraryImage], folder: str, query: str) -> list[LibraryImage]:
    """Images of one folder (all for ""), whose name or folder contains the query, without case."""
    needle = query.strip().casefold()
    return [image for image in images
            if (not folder or image.folder == folder) and needle in f"{image.name} {image.folder}".casefold()]


def library_folders(images: list[LibraryImage]) -> list[tuple[str, int]]:
    """Folders with their image count, in the order of first appearance."""
    counts: dict[str, int] = {}
    for image in images:
        counts[image.folder] = counts.get(image.folder, 0) + 1
    return list(counts.items())


def image_details(settings: Settings, db: Database, project_name: str, rel: str,
                  in_trash: bool = False) -> ImageDetails:
    """Size, date and, for a generated image, its description. NotFound for any other path.

    With in_trash only images of the trash list, named and placed as before they were deleted.
    """
    project = project_dir(settings, project_name)
    parts = rel.split("/")
    below = parts[1:] if in_trash else parts  # inside the trash only the trash folder itself is hidden
    if (not rel or not is_image_name(rel) or (in_trash and parts[0] != settings.folder_trash)
            or any(part.startswith(RESERVED_PREFIXES) or part == ".." for part in below)):
        raise NotFound(rel)
    file = resolve_inside(project, rel)
    if not file.is_file() or file.relative_to(project.resolve()).as_posix() != rel:
        raise NotFound(rel)
    try:
        with Image.open(file) as image:
            width, height = image.size
            file_format = "JPEG" if image.format == "MPO" else image.format or ""
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise NotFound(rel) from None
    if in_trash:
        original, record = trash_record(settings, db, project_name, project, rel)
    else:
        original, record = rel, image_record(settings, db, project_name, project, rel)
    folder, _, name = original.rpartition("/")
    stat = file.stat()
    job_id = record.meta.get("job_id") if record.meta else None
    return ImageDetails(
        rel_path=rel,
        name=name,
        folder=folder,
        width=width,
        height=height,
        file_format=file_format,
        size_bytes=stat.st_size,
        mtime=stat.st_mtime,
        meta=record.meta,
        job_id=job_id if isinstance(job_id, str) else None,
        result_id=record.result_id,
        result_status=record.result_status,
    )
