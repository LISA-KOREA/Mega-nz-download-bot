import os
import re
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

GiB = 1024 ** 3
MiB = 1024 ** 2


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


def _ids(name: str) -> set[int]:
    raw = os.getenv(name, "").replace(" ", "")
    return {int(x) for x in raw.split(",") if x.isdigit()}


BOT_TOKEN = os.getenv("BOT_TOKEN", "")
API_ID = os.getenv("API_ID", "")
API_HASH = os.getenv("API_HASH", "")

_missing = [k for k, v in (("BOT_TOKEN", BOT_TOKEN), ("API_ID", API_ID), ("API_HASH", API_HASH)) if not v]
if _missing:
    raise SystemExit(f"Missing values in .env: {', '.join(_missing)}")
if not API_ID.isdigit():
    raise SystemExit("API_ID in .env must be a number")
API_ID = int(API_ID)

MEGA_EMAIL = os.getenv("MEGA_EMAIL", "").strip()
MEGA_PASSWORD = os.getenv("MEGA_PASSWORD", "").strip()

ALLOWED_USERS = _ids("ALLOWED_USERS")
MAX_CONCURRENT = max(1, int(_float("MAX_CONCURRENT", 2)))
MAX_DOWNLOAD_BYTES = int(_float("MAX_DOWNLOAD_GB", 10) * GiB)
MAX_EXTRACT_BYTES = int(_float("MAX_EXTRACT_GB", 10) * GiB)
MAX_FILES = max(1, int(_float("MAX_FILES", 50)))
MIN_FREE_BYTES = int(_float("MIN_FREE_GB", 2) * GiB)

PART_SIZE = 1950 * MiB
COPY_BUF = 8 * MiB
PROGRESS_INTERVAL = 3.0
MAX_LINKS_PER_MESSAGE = 3

SESSION_NAME = "MegaDownloadBot"
DOWNLOAD_ROOT = Path("downloads")
CREDIT = "❤️ by @NT_BOT_CHANNEL"

LINK_RE = re.compile(
    r"https?://(?:www\.)?mega\.(?:nz|io|co\.nz)/"
    r"(?:(?:file|folder)/[\w-]+#[\w-]+(?:/(?:file|folder)/[\w-]+)?"
    r"|#F?![\w-]+![\w-]+)"
)
FOLDER_RE = re.compile(r"/folder/|#F!")
