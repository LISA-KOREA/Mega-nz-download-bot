# ©️ LISA-KOREA | @LISA_FAN_LK | NT_BOT_CHANNEL | LISA-KOREA/Mega-nz-download-bot

import asyncio
import errno
import logging
import math
import shutil
import threading
import time
import uuid
import zipfile
from pathlib import Path

from mega import Mega
from mega.contrib.pyrogram import PyrogramProgress  # Mega.pyFork[telegram]
from mega.crypto import base64_to_a32
from mega.errors import MegaError, RequestError, TransferCancelled
from pyrogram import Client, filters
from pyrogram.enums import ParseMode
from pyrogram.errors import FloodWait, MessageNotModified

from plugins import config as cfg
from plugins.helpers import extract_zip, friendly_error, md_code, safe_name
from plugins.utils import JOBS, USER_JOBS, Job, UserError, bar, cancel_kb, human

logger = logging.getLogger("MegaBot")

SEMAPHORE = asyncio.Semaphore(cfg.MAX_CONCURRENT)
MEGA_OPTIONS = {"timeout": 60, "max_retries": 4}
UPLOAD_RETRIES = 3

# --------------------------------------------------------------------------
# Mega account session (optional). Public links work without logging in;
# a logged-in account just gets a bigger transfer quota. The session is
# created once and shared, so jobs don't redo the slow password derivation.
# --------------------------------------------------------------------------
_session_lock = threading.Lock()
_session: dict | None = None
_login_failed_until = 0.0


def _account_session() -> dict | None:
    global _session, _login_failed_until
    if not (cfg.MEGA_EMAIL and cfg.MEGA_PASSWORD):
        return None
    with _session_lock:
        if _session:
            return _session
        if time.monotonic() < _login_failed_until:
            return None
        try:
            with Mega(MEGA_OPTIONS) as m:
                m.login(cfg.MEGA_EMAIL, cfg.MEGA_PASSWORD)
                _session = m.export_session()
        except Exception as exc:  # wrong password, network... -> go anonymous
            logger.warning("Mega login failed, continuing without account: %s", exc)
            _login_failed_until = time.monotonic() + 600
            return None
        return _session


def _drop_session():
    global _session
    with _session_lock:
        _session = None


def _new_client() -> Mega:
    m = Mega(MEGA_OPTIONS)
    data = _account_session()
    if data:
        m.sid = data["sid"]
        m.master_key = base64_to_a32(data["master_key"])
    return m


# --------------------------------------------------------------------------
# Telegram progress plumbing
# --------------------------------------------------------------------------
class Reporter:
    """Edits the status message (event-loop side)."""

    def __init__(self, message, job_id: str):
        self.msg = message
        self.kb = cancel_kb(job_id)
        self._last = 0.0
        self._up_label = None
        self._up_start = 0.0

    async def set(self, text: str, force: bool = False, keyboard: bool = True):
        now = time.monotonic()
        if not force and now - self._last < cfg.PROGRESS_INTERVAL:
            return
        self._last = now
        try:
            await self.msg.edit_text(text, reply_markup=self.kb if keyboard else None)
        except MessageNotModified:
            pass
        except FloodWait as e:
            self._last = now + e.value
        except Exception as e:
            logger.debug("Status edit failed: %s", e)

    async def upload_progress(self, current: int, total: int, label: str):
        now = time.monotonic()
        if label != self._up_label:
            self._up_label, self._up_start = label, now
        pct = current * 100 / total if total else 0
        speed = current / max(now - self._up_start, 1)
        eta = f"  •  ETA {int((total - current) / speed)}s" if speed > 0 and total > current else ""
        await self.set(
            f"📤 **Uploading** {label}\n{bar(pct)} {pct:.0f}%\n"
            f"{human(current)} / {human(total)}  •  {human(speed)}/s{eta}"
        )


class ThreadMessage:
    """
    Lets code running in a worker thread edit a pyrogram message.
    PyrogramProgress calls ``message.edit(...)`` synchronously; we hop onto
    the bot's event loop and wait for the result.
    """

    def __init__(self, message, loop: asyncio.AbstractEventLoop):
        self._message = message
        self._loop = loop

    def edit(self, text, **kwargs):
        fut = asyncio.run_coroutine_threadsafe(self._message.edit_text(text, **kwargs), self._loop)
        return fut.result(timeout=30)


class JobProgress(PyrogramProgress):
    """Telegram progress from Mega.pyFork[telegram] plus size/disk guards."""

    def __init__(self, message, job: Job, label: str):
        super().__init__(
            message,
            interval=cfg.PROGRESS_INTERVAL,
            cancel_event=job.cancel_event,
            cancel_callback_data=f"cancel:{job.id}",
            title=f"📥**Downloading Mega Link...** {label}".strip(),
        )
        self.reason: str | None = None
        self._disk_checked = 0.0
        self._dir: Path | None = None

    def watch(self, directory: Path):
        self._dir = directory

    def __call__(self, done, total, name):
        if total and total > cfg.MAX_DOWNLOAD_BYTES:
            self.reason = "too_big"
            return False
        now = time.monotonic()
        if self._dir and now - self._disk_checked > 5:
            self._disk_checked = now
            if shutil.disk_usage(self._dir).free < 256 * cfg.MiB:
                self.reason = "disk"
                return False
        return super().__call__(done, total, name)


# --------------------------------------------------------------------------
# Download (runs in a worker thread)
# --------------------------------------------------------------------------
def _download_sync(url: str, workdir: Path, progress: JobProgress) -> Path:
    workdir.mkdir(parents=True, exist_ok=True)
    progress.watch(workdir)

    for attempt in (1, 2):
        m = _new_client()
        try:
            name = None
            try:
                info = m.get_public_url_info(url)
            except RequestError:
                raise
            except Exception as exc:  # info is a nice-to-have, download decides
                logger.debug("get_public_url_info failed: %s", exc)
                info = None
            if info:
                size = info.get("size") or 0
                name = info.get("name")
                if size > cfg.MAX_DOWNLOAD_BYTES:
                    raise UserError(f"File is {human(size)}, above the {human(cfg.MAX_DOWNLOAD_BYTES)} limit.")
                free = shutil.disk_usage(workdir).free
                if free < size + 256 * cfg.MiB:
                    raise UserError(f"Not enough free disk space for {human(size)}.")

            dest_filename = safe_name(name) if name else None
            try:
                return Path(m.download_url(url, dest_path=str(workdir),
                                           dest_filename=dest_filename, progress_callback=progress))
            except OSError as exc:
                if exc.errno != errno.ENAMETOOLONG:
                    raise
                return Path(m.download_url(url, dest_path=str(workdir),
                                           dest_filename="download", progress_callback=progress))
        except RequestError as exc:
            if exc.code == -15 and attempt == 1:  # ESID: cached account session expired
                _drop_session()
                continue
            raise
        finally:
            m.close()
    raise UserError("Mega session problem. Please try again.")  # pragma: no cover


async def mega_download(job: Job, message, link: str, workdir: Path, label: str) -> Path:
    loop = asyncio.get_running_loop()
    progress = JobProgress(ThreadMessage(message, loop), job, label)
    fut = asyncio.ensure_future(asyncio.to_thread(_download_sync, link, workdir, progress))
    try:
        return await asyncio.shield(fut)
    except asyncio.CancelledError:
        # Stop the thread at its next chunk and wait briefly so the temp file is cleaned up.
        job.cancel_event.set()
        try:
            await asyncio.wait_for(asyncio.shield(fut), 20)
        except BaseException:
            pass
        raise
    except TransferCancelled:
        if progress.reason == "too_big":
            raise UserError(f"File is above the {human(cfg.MAX_DOWNLOAD_BYTES)} limit.")
        if progress.reason == "disk":
            raise UserError("Server is out of disk space.")
        raise asyncio.CancelledError()
    except UserError:
        raise
    except (MegaError, OSError, Exception) as exc:
        logger.warning("Mega download failed: %r", exc)
        raise UserError(friendly_error(exc))


# --------------------------------------------------------------------------
# Archives
# --------------------------------------------------------------------------
def list_files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file() and not p.name.startswith("megapy_"))


async def expand_archives(files: list[Path], workdir: Path, reporter: Reporter) -> list[Path]:
    result: list[Path] = []
    for f in files:
        if f.suffix.lower() == ".zip" and zipfile.is_zipfile(f):
            dest = workdir / "_extracted" / f"{f.stem}_{uuid.uuid4().hex[:6]}"
            try:
                await reporter.set(f"📦 Extracting `{md_code(f.name)}`...", force=True)
                await asyncio.to_thread(extract_zip, f, dest, cfg.MAX_FILES * 4, cfg.MAX_EXTRACT_BYTES)
                f.unlink()
                result.extend(await asyncio.to_thread(list_files, dest))
                continue
            except (zipfile.BadZipFile, RuntimeError, NotImplementedError, ValueError, OSError) as e:
                logger.info("Not extracting %s: %s", f.name, e)
                shutil.rmtree(dest, ignore_errors=True)
        result.append(f)
    return result


# --------------------------------------------------------------------------
# Upload to Telegram
# --------------------------------------------------------------------------
def _write_part(src: Path, dst: Path, offset: int, length: int):
    with src.open("rb") as fi, dst.open("wb") as fo:
        fi.seek(offset)
        remaining = length
        while remaining > 0:
            buf = fi.read(min(cfg.COPY_BUF, remaining))
            if not buf:
                break
            fo.write(buf)
            remaining -= len(buf)


async def send_doc(client: Client, chat_id: int, path: Path, caption: str, reporter: Reporter, label: str):
    last_exc: Exception | None = None
    for attempt in range(1, UPLOAD_RETRIES + 1):
        try:
            return await client.send_document(
                chat_id,
                document=str(path),
                caption=caption[:1000],
                parse_mode=ParseMode.DISABLED,  # file names may contain * _ ` etc.
                force_document=True,
                progress=reporter.upload_progress,
                progress_args=(label,),
            )
        except FloodWait as e:
            logger.warning("FloodWait %ss", e.value)
            await asyncio.sleep(e.value + 1)
        except (TimeoutError, ConnectionError) as e:  # transient network trouble
            last_exc = e
            logger.warning("Upload attempt %s/%s failed: %r", attempt, UPLOAD_RETRIES, e)
            await asyncio.sleep(2 * attempt)
    if last_exc:
        raise UserError("Upload to Telegram kept failing (network). Try again later.")
    raise UserError("Telegram rate limit hit repeatedly. Try again later.")


async def upload_file(client: Client, chat_id: int, path: Path, root: Path, reporter: Reporter, idx: int, total: int):
    size = path.stat().st_size
    if size == 0:
        logger.info("Skipping empty file %s", path.name)
        return False

    rel = path.relative_to(root).as_posix() if path.is_relative_to(root) else path.name
    tag = f"[{idx}/{total}] " if total > 1 else ""

    if size <= cfg.PART_SIZE:
        await send_doc(client, chat_id, path, f"📄 {rel}\n{cfg.CREDIT}", reporter, f"{tag}`{md_code(path.name)}`")
        return True

    parts = math.ceil(size / cfg.PART_SIZE)
    for i in range(parts):
        part = path.with_name(f"{path.name}.{i + 1:03d}")
        await asyncio.to_thread(_write_part, path, part, i * cfg.PART_SIZE, cfg.PART_SIZE)
        try:
            caption = (f"📦 {rel} — part {i + 1}/{parts}\n"
                       f"Join: cat \"{path.name}\".0* > \"{path.name}\" (or 7-Zip)\n{cfg.CREDIT}")
            await send_doc(client, chat_id, part, caption, reporter,
                           f"{tag}`{md_code(part.name)}` ({i + 1}/{parts})")
        finally:
            part.unlink(missing_ok=True)
    return True


# --------------------------------------------------------------------------
# Job orchestration
# --------------------------------------------------------------------------
async def run_job(client: Client, message, links: list[str], job: Job):
    workdir = cfg.DOWNLOAD_ROOT / job.id
    status = await message.reply("⏳ **Queued...**", reply_markup=cancel_kb(job.id))
    reporter = Reporter(status, job.id)
    started = time.monotonic()
    sent = 0
    failed: list[str] = []
    skipped = 0
    note = ""

    try:
        if shutil.disk_usage(cfg.DOWNLOAD_ROOT).free < cfg.MIN_FREE_BYTES:
            raise UserError("Server is low on disk space. Please try again later.")

        async with SEMAPHORE:
            for n, link in enumerate(links, 1):
                label = f"(link {n}/{len(links)})" if len(links) > 1 else ""
                sub = workdir / str(n)

                await reporter.set(f"📥 **Starting download** {label}", force=True)
                downloaded = await mega_download(job, status, link, sub, label)
                files = await expand_archives([downloaded], sub, reporter)

                if len(files) > cfg.MAX_FILES:
                    note = f"\n⚠️ Only the first {cfg.MAX_FILES} of {len(files)} files were sent."
                    files = files[:cfg.MAX_FILES]

                for i, f in enumerate(files, 1):
                    try:
                        if await upload_file(client, message.chat.id, f, sub, reporter, i, len(files)):
                            sent += 1
                        else:
                            skipped += 1
                    except (asyncio.CancelledError, UserError):
                        raise
                    except Exception:
                        logger.exception("Upload failed for %s", f.name)
                        failed.append(f.name)
                    finally:
                        f.unlink(missing_ok=True)

        elapsed = time.monotonic() - started
        extra = ""
        if skipped:
            extra += f"\nℹ️ {skipped} empty file(s) skipped."
        if failed:
            extra += f"\n⚠️ {len(failed)} file(s) failed to upload: " + ", ".join(f"`{md_code(x)}`" for x in failed[:5])
        await reporter.set(f"✅ **Done!** Sent {sent} file(s) in {elapsed:.1f}s.{note}{extra}",
                           force=True, keyboard=False)

    except asyncio.CancelledError:
        job.cancel_event.set()
        await reporter.set("🛑 **Cancelled.**", force=True, keyboard=False)
    except UserError as e:
        await reporter.set(f"❌ **Error:** {e}", force=True, keyboard=False)
    except Exception:
        logger.exception("Unexpected error in job %s", job.id)
        await reporter.set("❌ **Something went wrong.** Please try again later.", force=True, keyboard=False)
    finally:
        job.cancel_event.set()  # make sure no worker thread keeps running
        JOBS.pop(job.id, None)
        if USER_JOBS.get(job.user_id) == job.id:
            USER_JOBS.pop(job.user_id, None)
        await asyncio.to_thread(shutil.rmtree, workdir, True)


def allowed(user_id: int | None) -> bool:
    return not cfg.ALLOWED_USERS or (user_id in cfg.ALLOWED_USERS)


@Client.on_callback_query(filters.regex(r"^cancel:(\w+)$"))
async def cancel_callback(client, cq):
    job = JOBS.get(cq.matches[0].group(1))
    if not job:
        return await cq.answer("This job has already finished.", show_alert=False)
    if job.user_id != cq.from_user.id:
        return await cq.answer("Not your download.", show_alert=True)
    job.cancel()
    await cq.answer("Cancelling...")


@Client.on_message(filters.text & filters.regex(cfg.LINK_RE))
async def handle_mega_link(client, message):
    user_id = message.from_user.id if message.from_user else None
    if user_id is None:
        return
    if not allowed(user_id):
        return await message.reply("🚫 You are not authorised to use this bot.")
    if user_id in USER_JOBS:
        return await message.reply("⏳ You already have a download running. Wait for it or use /cancel.")

    found = list(dict.fromkeys(m.group(0) for m in cfg.LINK_RE.finditer(message.text)))
    links = [l for l in found if not cfg.FOLDER_RE.search(l)][:cfg.MAX_LINKS_PER_MESSAGE]
    if not links:
        return await message.reply("🚫 Folder links are not supported. Please send a Mega **file** link.")

    job = Job(id=uuid.uuid4().hex[:10], user_id=user_id)
    JOBS[job.id] = job
    USER_JOBS[user_id] = job.id
    job.task = asyncio.create_task(run_job(client, message, links, job))
