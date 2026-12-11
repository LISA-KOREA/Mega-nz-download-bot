import asyncio
import threading
import time
from dataclasses import dataclass, field

from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

START_TIME = time.monotonic()


@dataclass
class Job:
    id: str
    user_id: int
    task: asyncio.Task | None = None
    # Set to stop the worker thread (download) at its next progress tick.
    cancel_event: threading.Event = field(default_factory=threading.Event)

    def cancel(self):
        self.cancel_event.set()
        if self.task and not self.task.done():
            self.task.cancel()


JOBS: dict[str, Job] = {}
USER_JOBS: dict[int, str] = {}


class UserError(Exception):
    pass


def human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def duration(seconds: float) -> str:
    d, rem = divmod(int(seconds), 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    parts = [f"{d}d" if d else "", f"{h}h" if h else "", f"{m}m" if m else "", f"{s}s"]
    return " ".join(p for p in parts if p)


def bar(pct: float, width: int = 12) -> str:
    pct = max(0.0, min(100.0, pct))
    filled = int(width * pct / 100)
    return "■" * filled + "□" * (width - filled)


def cancel_kb(job_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("🛑 Cancel", callback_data=f"cancel:{job_id}")]])
