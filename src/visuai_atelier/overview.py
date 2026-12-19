"""What a project card shows, kept for a short time: listing the folders of many projects on the NAS is slow."""

import threading
from dataclasses import dataclass
from datetime import datetime, timedelta

from .clock import Clock, utcnow
from .config import Settings
from .db import Database
from .inbox import count_inbox
from .library import reference_library
from .projects import project_dir

PREVIEW_COUNT = 4


@dataclass(frozen=True)
class ProjectSummary:
    name: str
    image_count: int  # in all folders but the inbox, whatever the Library on Generate shows
    inbox_count: int
    previews: list[str]  # the newest images, project-relative
    last_activity: float | None  # Unix time of the newest image or job


def project_summary(settings: Settings, db: Database, name: str) -> ProjectSummary:
    """NotFound if the project folder is gone."""
    images = sorted(reference_library(settings, project_dir(settings, name)), key=lambda image: image.mtime,
                    reverse=True)
    with db.connect() as conn:
        last_job = conn.execute("SELECT MAX(created_at) FROM jobs WHERE project = ?", (name,)).fetchone()[0]
    times = [images[0].mtime] if images else []
    if last_job:
        times.append(datetime.fromisoformat(last_job).timestamp())
    return ProjectSummary(
        name=name,
        image_count=len(images),
        inbox_count=count_inbox(db, name),
        previews=[image.rel_path for image in images[:PREVIEW_COUNT]],
        last_activity=max(times, default=None),
    )


class OverviewCache:
    """Summaries for `ttl`; forget(name) after every change to the project's images, results or jobs."""

    def __init__(self, ttl: timedelta = timedelta(seconds=60), clock: Clock = utcnow) -> None:
        self.ttl = ttl
        self.clock = clock
        self._entries: dict[str, tuple[datetime, ProjectSummary]] = {}
        self._forgotten: dict[str, int] = {}  # forget() calls per project
        self._lock = threading.Lock()

    def summary(self, settings: Settings, db: Database, name: str) -> ProjectSummary:
        key = name.casefold()  # SMB ignores case
        now = self.clock()
        with self._lock:
            entry = self._entries.get(key)
            if entry is not None and now - entry[0] < self.ttl:
                return entry[1]
            forgotten = self._forgotten.get(key, 0)
        fresh = project_summary(settings, db, name)
        with self._lock:
            if self._forgotten.get(key, 0) == forgotten:  # a change while counting makes the count stale
                self._entries[key] = (now, fresh)
        return fresh

    def forget(self, name: str) -> None:
        key = name.casefold()
        with self._lock:
            self._entries.pop(key, None)
            self._forgotten[key] = self._forgotten.get(key, 0) + 1
