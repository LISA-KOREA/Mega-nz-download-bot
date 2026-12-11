"""Pure helpers (no pyrogram / mega imports) so they can be unit tested offline."""
import os
import zipfile
from pathlib import Path

MAX_NAME_BYTES = 200  # leave room for ".001" part suffixes and filesystem limits (255)


def md_code(text: str) -> str:
    """Make text safe to place inside a Markdown `code span`."""
    return str(text).replace("`", "'").replace("\n", " ")


def safe_name(name: str, limit: int = MAX_NAME_BYTES) -> str:
    """Shorten a file name to ``limit`` bytes (UTF-8), keeping the extension."""
    name = os.path.basename(str(name).replace("\\", "/")).strip() or "download"
    if len(name.encode("utf-8")) <= limit:
        return name
    stem, ext = os.path.splitext(name)
    ext = ext if len(ext.encode("utf-8")) <= 20 else ""
    budget = limit - len(ext.encode("utf-8"))
    stem = stem.encode("utf-8")[:budget].decode("utf-8", errors="ignore")
    return (stem or "download") + ext


_MEGA_CODES = {
    "EOVERQUOTA": "Mega transfer quota exceeded. Try again later (or set MEGA_EMAIL/MEGA_PASSWORD).",
    "EGOINGOVERQUOTA": "Not enough Mega transfer quota left for this file.",
    "ENOENT": "File not found. The link may be removed or invalid.",
    "EBLOCKED": "This file is unavailable (blocked by Mega).",
    "EACCESS": "Access denied for this link.",
    "EKEY": "The link's decryption key is wrong.",
    "EEXPIRED": "The link has expired.",
    "ETEMPUNAVAIL": "File temporarily unavailable on Mega. Try again later.",
    "ERATELIMIT": "Mega is rate limiting this server. Try again in a minute.",
    "EAGAIN": "Mega is busy right now. Try again in a minute.",
    "ESID": "Mega session expired. Please try again.",
}


def friendly_error(exc: BaseException) -> str:
    """Translate a library / network exception into a short user message."""
    name = getattr(exc, "name", None)  # RequestError.name, e.g. 'EOVERQUOTA'
    if name in _MEGA_CODES:
        return _MEGA_CODES[name]

    status = getattr(getattr(exc, "response", None), "status_code", None)
    if status in (509, 429):
        return "Mega bandwidth quota exceeded for this server. Try again later."
    if status in (403, 404, 410):
        return "The download link expired or the file is gone. Try again."

    text = str(exc) or exc.__class__.__name__
    if "Url key missing" in text:
        return "That doesn't look like a valid Mega file link."
    if "Mismatched mac" in text:
        return "Downloaded file is corrupted (MAC mismatch). Please try again."
    if "truncated" in text.lower():
        return "Connection to Mega dropped mid-download. Please try again."
    if "not accessible" in text.lower():
        return "File is not accessible on Mega right now. Try again later."
    if exc.__class__.__name__ in ("ConnectionError", "Timeout", "ReadTimeout", "ConnectTimeout"):
        return "Network error while talking to Mega. Please try again."
    return f"Mega download failed: {text[:200]}"


def extract_zip(zip_path: Path, dest: Path, max_entries: int, max_bytes: int, buf: int = 8 * 1024 * 1024):
    """
    Extract a zip with real (not just declared) size accounting and path checks.
    Raises ValueError for unsafe / oversized archives.
    """
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    written = 0
    with zipfile.ZipFile(zip_path) as zf:
        infos = zf.infolist()
        if len(infos) > max_entries:
            raise ValueError("too many entries")
        if sum(i.file_size for i in infos) > max_bytes:
            raise ValueError("archive too large to extract")
        for info in infos:
            if info.is_dir():
                continue
            target = (root / info.filename).resolve()
            if not target.is_relative_to(root):
                raise ValueError("unsafe path in archive")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, target.open("wb") as out:
                while True:
                    chunk = src.read(buf)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > max_bytes:  # declared sizes can lie (zip bombs)
                        raise ValueError("archive too large to extract")
                    out.write(chunk)
