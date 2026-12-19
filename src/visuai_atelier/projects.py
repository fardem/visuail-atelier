"""Projects are folders in BASE_DIR. The file system is the source of truth.

Names must work on Windows/SMB, so the folders stay visible in Explorer and
DaVinci. Names starting with `_ . @ #` are reserved for the app and for NAS
system folders (e.g. Synology `@eaDir`, `#recycle`) and are never projects.
"""

from collections.abc import Iterable
from pathlib import Path

from .config import WINDOWS_RESERVED, Settings
from .db import Database
from .errors import UserError

MAX_NAME_LENGTH = 64
INVALID_CHARS = frozenset('<>:"/\\|?*')
RESERVED_PREFIXES = ("_", ".", "@", "#")
DEFAULT_FOLDER_TEMPLATE = ("References/Characters", "References/Locations", "References/Sheets",
                           "Images/Startframes", "Images/Scenes/Intro", "Images/Scenes/Verse_1", "Images/Scenes/Chorus")
FOLDER_TEMPLATE_SETTING = "ui.folder_template"


class InvalidName(ValueError):
    pass


class NotFound(LookupError):
    pass


def validate_name(name: str) -> str:
    """Return name if it is a safe folder name, else raise InvalidName."""
    if not 1 <= len(name) <= MAX_NAME_LENGTH:
        raise InvalidName(f"name must be 1 to {MAX_NAME_LENGTH} characters")
    if any(char in INVALID_CHARS or ord(char) < 32 for char in name):
        raise InvalidName('name must not contain < > : " / \\ | ? * or control characters')
    if name.startswith(RESERVED_PREFIXES) or name[0] == " ":
        raise InvalidName("name must not start with _ . @ # or a space")
    if name[-1] in ". ":
        raise InvalidName("name must not end with a dot or a space")
    if name.split(".")[0].upper() in WINDOWS_RESERVED:
        raise InvalidName("name is reserved on Windows")
    return name


def standard_folders(settings: Settings) -> tuple[str, ...]:
    return (
        settings.folder_inbox,
        settings.folder_references,
        settings.folder_images,
        settings.folder_original,
        settings.folder_meta,
    )


def _is_valid(name: str) -> bool:
    try:
        validate_name(name)
    except InvalidName:
        return False
    return True


def list_projects(settings: Settings) -> list[str]:
    """All usable folders directly in BASE_DIR, sorted case-insensitively."""
    names = [entry.name for entry in settings.base_dir.iterdir() if entry.is_dir() and _is_valid(entry.name)]
    return sorted(names, key=str.casefold)


def list_unusable_folders(settings: Settings) -> list[tuple[str, str]]:
    """Folders in BASE_DIR that look like projects but have names invalid on Windows/SMB.

    Folders starting with _ . @ # are internal on purpose and not listed.
    """
    unusable: list[tuple[str, str]] = []
    for entry in settings.base_dir.iterdir():
        if not entry.is_dir() or entry.name.startswith(RESERVED_PREFIXES):
            continue
        try:
            validate_name(entry.name)
        except InvalidName as exc:
            unusable.append((entry.name, str(exc)))
    return sorted(unusable, key=lambda item: item[0].casefold())


def project_dir(settings: Settings, name: str) -> Path:
    """Path of an existing project, else NotFound."""
    try:
        validate_name(name)
    except InvalidName as exc:
        raise NotFound(name) from exc
    path = settings.base_dir / name
    if not path.is_dir():
        raise NotFound(name)
    return path


def ensure_structure(settings: Settings, name: str) -> Path:
    """Create missing standard subfolders in an existing project folder."""
    path = project_dir(settings, name)
    for folder in standard_folders(settings):
        (path / folder).mkdir(exist_ok=True)
    return path


def create_project(settings: Settings, name: str, folders: Iterable[str] = ()) -> Path:
    """A new project with the standard subfolders, then `folders` (paths such as `Images/Scenes`)."""
    validate_name(name)
    path = settings.base_dir / name
    if any(entry.name.casefold() == name.casefold() for entry in settings.base_dir.iterdir()):  # SMB ignores case
        raise FileExistsError(name)
    path.mkdir()
    ensure_structure(settings, name)
    for rel in folders:
        create_subfolder(path, rel)
    return path


def create_subfolder(project: Path, rel: str) -> Path:
    """Create a nested folder such as `Shots/S01`; every segment is validated."""
    path = project
    for segment in rel.split("/"):
        path = path / validate_name(segment)
    path.mkdir(parents=True, exist_ok=True)
    return path


def resolve_inside(root: Path, rel: str) -> Path:
    """Resolve rel below root; raise NotFound if it would leave root (also via symlinks)."""
    if Path(rel).is_absolute():
        raise NotFound(rel)
    base = root.resolve()
    candidate = (base / rel).resolve()
    if not candidate.is_relative_to(base):
        raise NotFound(rel)
    return candidate


def folder_template(db: Database, settings: Settings) -> list[str]:
    """The folders that a new project gets when "Create folder template" is ticked: a leading `References` or
    `Images` stands for the configured folder, and lines that fail parse_folder_template are left out."""
    saved = db.get_setting(FOLDER_TEMPLATE_SETTING)
    tops = {"references": settings.folder_references, "images": settings.folder_images}
    usable: list[str] = []
    for rel in DEFAULT_FOLDER_TEMPLATE if saved is None else saved:
        top, slash, rest = rel.partition("/")
        try:
            usable += parse_folder_template(tops.get(top.casefold(), top) + slash + rest, settings)
        except UserError:
            continue
    return parse_folder_template("\n".join(usable), settings)


def parse_folder_template(text: str, settings: Settings) -> list[str]:
    """Folder paths in a project, one per line, not in the inbox; blank and repeated lines are dropped, and a folder
    keeps its first spelling (SMB ignores case). UserError names the first line that cannot be used."""
    spelling = {top.casefold(): top for top in (settings.folder_references, settings.folder_images)}
    paths: list[str] = []
    for number, line in enumerate(text.splitlines(), start=1):
        rel = line.strip().strip("/")
        if not rel:
            continue
        parts = rel.split("/")
        if parts[0].casefold() == settings.folder_inbox.casefold() or not all(_is_valid(part) for part in parts):
            raise UserError(f"folder template line {number} is not usable", "template.error.line", line=number,
                            path=line.strip())
        path = ""
        for part in parts:
            written = f"{path}/{part}" if path else part
            path = spelling.setdefault(written.casefold(), written)
        if path not in paths:
            paths.append(path)
    return paths
