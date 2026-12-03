"""
Mega.nz to Telegram downloader bot (Pyrogram + mega.py)

Files: bot.py (this file), config.py (settings from .env), mega_worker.py (runs mega.py in a killable process)

©️ LISA-KOREA | @LISA_FAN_LK | NT_BOT_CHANNEL | LISA-KOREA/Mega-nz-download-bot
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import shutil
import sys
import time
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path

from pyrogram import Client, filters, idle
from pyrogram.errors import FloodWait, MessageNotModified
from pyrogram.types import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup

import config as cfg

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("MegaBot")

WORKER = Path(__file__).resolve().with_name("mega_worker.py")
START_TIME = time.monotonic()

app = Client(cfg.SESSION_NAME, api_id=cfg.API_ID, api_hash=cfg.API_HASH, bot_token=cfg.BOT_TOKEN)

SEMAPHORE = asyncio.Semaphore(cfg.MAX_CONCURRENT)


@dataclass
class Job:
    id: str
    user_id: int
    task: asyncio.Task | None = None
    proc: asyncio.subprocess.Process | None = None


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
    filled = int(width * pct / 100)
    return "■" * filled + "□" * (width - filled)


START_TEXT = (
    "👋 **Hey {name}, welcome!**\n\n"
    "I turn **Mega.nz links into Telegram files** — fast, simple and free.\n\n"
    "**What I can do**\n"
    "• 📥 Download Mega file links\n"
    "• 📦 Auto-extract `.zip` archives\n"
    "• ✂️ Auto-split files bigger than 1.9 GB\n"
    "• 📊 Show live download and upload progress\n\n"
    "🚀 **To begin, just paste a Mega link below.**\n"
    "Need a hand? Tap **Help** or send /help."
)

HELP_TEXT = (
    "**🛠️ How to use**\n\n"
    f"1️⃣ Send a Mega.nz **file** link (up to {cfg.MAX_LINKS_PER_MESSAGE} links per message).\n"
    "2️⃣ I download it and send it back here with live progress.\n"
    "3️⃣ Big files are split into `.001`, `.002`… parts. Join them with 7-Zip, or on Linux/macOS:\n"
    "`cat file.ext.0* > file.ext`\n"
    "4️⃣ `.zip` files are extracted before sending.\n\n"
    "**📋 Commands**\n"
    "/start — welcome message\n"
    "/help — this guide\n"
    "/about — about the bot\n"
    "/status — your job, server load and uptime\n"
    "/ping — check bot speed\n"
    "/cancel — stop your running download\n\n"
    "💡 Folder links are not supported. One download per user at a time."
)

ABOUT_TEXT = (
    "🤖 **About this bot**\n\n"
    "Downloads Mega.nz files and delivers them straight to Telegram.\n\n"
    "• Per-file limit: ~1.9 GB (larger files are split)\n"
    f"• Max download size: {human(cfg.MAX_DOWNLOAD_BYTES)}\n"
    "• Zips and multi-link messages supported\n\n"
    "✨ Created by [@NT_BOT_CHANNEL](https://t.me/NT_BOT_CHANNEL)"
)

MEGA_ERRORS = (
    ("EOVERQUOTA", "Mega transfer quota exceeded. Try again later."),
    ("ENOENT", "File not found. The link may be removed or invalid."),
    ("EBLOCKED", "This file is unavailable (blocked by Mega)."),
    ("EACCESS", "Access denied for this link."),
    ("EKEY", "The link's decryption key is wrong."),
)


def friendly_error(message: str) -> str:
    for code, text in MEGA_ERRORS:
        if code in message:
            return text
    return f"Mega download failed: {message[:200]}"


def dir_size(root: Path) -> int:
    total = 0
    for p in root.rglob("*"):
        try:
            if p.is_file():
                total += p.stat().st_size
        except OSError:
            pass
    return total


def list_files(root: Path) -> list[Path]:
    return sorted(
        p for p in root.rglob("*")
        if p.is_file() and not p.name.startswith("megapy_")
    )


def cancel_kb(job_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("🛑 Cancel", callback_data=f"cancel:{job_id}")]])


def main_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("ℹ️ Help", callback_data="help"),
        InlineKeyboardButton("📄 About", callback_data="about"),
    ]])


def back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="back")]])


class Reporter:
    def __init__(self, message, job_id: str):
        self.msg = message
        self.kb = cancel_kb(job_id)
        self._last = 0.0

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
        pct = current * 100 / total if total else 0
        await self.set(f"📤 **Uploading** {label}\n{bar(pct)} {pct:.0f}%  ({human(current)} / {human(total)})")


async def _read_events(stream, state: dict):
    async for raw in stream:
        try:
            event = json.loads(raw)
        except ValueError:
            continue
        kind = event.get("type")
        if kind == "info":
            state["name"] = event.get("name")
            state["size"] = event.get("size")
        elif kind == "error":
            state["error"] = event.get("message")


async def mega_download(job: Job, link: str, workdir: Path, reporter: Reporter, label: str) -> list[Path]:
    workdir.mkdir(parents=True, exist_ok=True)

    proc = await asyncio.create_subprocess_exec(
        sys.executable, str(WORKER), link, str(workdir),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(WORKER.parent),
    )
    job.proc = proc
    state: dict = {}
    stdout_task = asyncio.create_task(_read_events(proc.stdout, state))
    stderr_task = asyncio.create_task(proc.stderr.read())
    started = time.monotonic()

    try:
        while True:
            try:
                await asyncio.wait_for(proc.wait(), timeout=cfg.PROGRESS_INTERVAL)
                break
            except asyncio.TimeoutError:
                pass

            total = state.get("size") or 0
            if total > cfg.MAX_DOWNLOAD_BYTES:
                raise UserError(f"File is {human(total)}, above the {human(cfg.MAX_DOWNLOAD_BYTES)} limit.")

            size = await asyncio.to_thread(dir_size, workdir)
            if size > cfg.MAX_DOWNLOAD_BYTES:
                raise UserError(f"Download exceeds the {human(cfg.MAX_DOWNLOAD_BYTES)} limit and was stopped.")
            if shutil.disk_usage(workdir).free < 256 * cfg.MiB:
                raise UserError("Server is out of disk space.")

            speed = size / max(time.monotonic() - started, 1)
            name = f"`{state['name']}`\n" if state.get("name") else ""
            if total:
                pct = min(size * 100 / total, 100)
                text = (f"📥 **Downloading** {label}\n{name}{bar(pct)} {pct:.0f}%\n"
                        f"{human(size)} / {human(total)}  •  {human(speed)}/s")
            else:
                text = f"📥 **Downloading** {label}\n{name}{human(size)} so far  •  {human(speed)}/s"
            await reporter.set(text)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        job.proc = None

    await stdout_task
    err = (await stderr_task).decode(errors="replace").strip()

    if proc.returncode != 0:
        logger.warning("mega_worker failed (%s): %s | %s", proc.returncode, state.get("error"), err[-300:])
        message = state.get("error") or (err.splitlines()[-1] if err else "unknown error")
        raise UserError(friendly_error(message))

    files = await asyncio.to_thread(list_files, workdir)
    if not files:
        raise UserError("Nothing was downloaded (invalid, expired or quota-limited link?).")
    return files


def _extract_zip(zip_path: Path, dest: Path):
    with zipfile.ZipFile(zip_path) as zf:
        infos = zf.infolist()
        if len(infos) > cfg.MAX_FILES * 4:
            raise ValueError("too many entries")
        if sum(i.file_size for i in infos) > cfg.MAX_EXTRACT_BYTES:
            raise ValueError("archive too large to extract")
        zf.extractall(dest)


async def expand_archives(files: list[Path], workdir: Path, reporter: Reporter) -> list[Path]:
    result: list[Path] = []
    for f in files:
        if f.suffix.lower() == ".zip" and zipfile.is_zipfile(f):
            dest = workdir / "_extracted" / f"{f.stem}_{uuid.uuid4().hex[:6]}"
            try:
                await reporter.set(f"📦 Extracting `{f.name}`...", force=True)
                await asyncio.to_thread(_extract_zip, f, dest)
                f.unlink()
                result.extend(await asyncio.to_thread(list_files, dest))
                continue
            except (zipfile.BadZipFile, RuntimeError, NotImplementedError, ValueError, OSError) as e:
                logger.info("Not extracting %s: %s", f.name, e)
                shutil.rmtree(dest, ignore_errors=True)
        result.append(f)
    return result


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
    for _ in range(3):
        try:
            return await client.send_document(
                chat_id,
                document=str(path),
                caption=caption[:1000],
                force_document=True,
                progress=reporter.upload_progress,
                progress_args=(label,),
            )
        except FloodWait as e:
            logger.warning("FloodWait %ss", e.value)
            await asyncio.sleep(e.value + 1)
    raise UserError("Telegram rate limit hit repeatedly. Try again later.")


async def upload_file(client: Client, chat_id: int, path: Path, root: Path, reporter: Reporter, idx: int, total: int):
    size = path.stat().st_size
    if size == 0:
        logger.info("Skipping empty file %s", path.name)
        return False

    rel = path.relative_to(root).as_posix() if path.is_relative_to(root) else path.name
    tag = f"[{idx}/{total}] " if total > 1 else ""

    if size <= cfg.PART_SIZE:
        await send_doc(client, chat_id, path, f"📄 {rel}\n{cfg.CREDIT}", reporter, f"{tag}`{path.name}`")
        return True

    parts = math.ceil(size / cfg.PART_SIZE)
    for i in range(parts):
        part = path.with_name(f"{path.name}.{i + 1:03d}")
        await asyncio.to_thread(_write_part, path, part, i * cfg.PART_SIZE, cfg.PART_SIZE)
        try:
            caption = (f"📦 {rel} — part {i + 1}/{parts}\n"
                       f"Join: `cat \"{path.name}\".0* > \"{path.name}\"` (or 7-Zip)\n{cfg.CREDIT}")
            await send_doc(client, chat_id, part, caption, reporter, f"{tag}`{part.name}` ({i + 1}/{parts})")
        finally:
            part.unlink(missing_ok=True)
    return True


async def run_job(client: Client, message, links: list[str], job: Job):
    workdir = cfg.DOWNLOAD_ROOT / job.id
    status = await message.reply("⏳ **Queued...**", reply_markup=cancel_kb(job.id))
    reporter = Reporter(status, job.id)
    started = time.monotonic()
    sent = 0
    note = ""

    try:
        if shutil.disk_usage(cfg.DOWNLOAD_ROOT).free < cfg.MIN_FREE_BYTES:
            raise UserError("Server is low on disk space. Please try again later.")

        async with SEMAPHORE:
            for n, link in enumerate(links, 1):
                label = f"(link {n}/{len(links)})" if len(links) > 1 else ""
                sub = workdir / str(n)

                await reporter.set(f"📥 **Starting download** {label}", force=True)
                files = await mega_download(job, link, sub, reporter, label)
                files = await expand_archives(files, sub, reporter)

                if len(files) > cfg.MAX_FILES:
                    note = f"\n⚠️ Only the first {cfg.MAX_FILES} of {len(files)} files were sent."
                    files = files[:cfg.MAX_FILES]

                for i, f in enumerate(files, 1):
                    if await upload_file(client, message.chat.id, f, sub, reporter, i, len(files)):
                        sent += 1
                    f.unlink(missing_ok=True)

        elapsed = time.monotonic() - started
        await reporter.set(f"✅ **Done!** Sent {sent} file(s) in {elapsed:.1f}s.{note}", force=True, keyboard=False)

    except asyncio.CancelledError:
        await reporter.set("🛑 **Cancelled.**", force=True, keyboard=False)
    except UserError as e:
        await reporter.set(f"❌ **Error:** {e}", force=True, keyboard=False)
    except Exception:
        logger.exception("Unexpected error in job %s", job.id)
        await reporter.set("❌ **Something went wrong.** Please try again later.", force=True, keyboard=False)
    finally:
        if job.proc and job.proc.returncode is None:
            job.proc.kill()
        JOBS.pop(job.id, None)
        if USER_JOBS.get(job.user_id) == job.id:
            USER_JOBS.pop(job.user_id, None)
        await asyncio.to_thread(shutil.rmtree, workdir, True)


def allowed(user_id: int | None) -> bool:
    return not cfg.ALLOWED_USERS or (user_id in cfg.ALLOWED_USERS)


def start_text(user) -> str:
    name = user.first_name if user and user.first_name else "there"
    return START_TEXT.format(name=name)


@app.on_message(filters.command("start"))
async def start_cmd(client, message):
    await message.reply_text(start_text(message.from_user), reply_markup=main_keyboard())


@app.on_message(filters.command("help"))
async def help_cmd(client, message):
    await message.reply_text(HELP_TEXT, reply_markup=back_keyboard())


@app.on_message(filters.command("about"))
async def about_cmd(client, message):
    await message.reply_text(ABOUT_TEXT, disable_web_page_preview=True, reply_markup=back_keyboard())


@app.on_message(filters.command("ping"))
async def ping_cmd(client, message):
    t0 = time.monotonic()
    sent = await message.reply_text("🏓 Pinging...")
    ms = (time.monotonic() - t0) * 1000
    await sent.edit_text(f"🏓 **Pong!** `{ms:.0f} ms`")


@app.on_message(filters.command("status"))
async def status_cmd(client, message):
    user_id = message.from_user.id if message.from_user else 0
    mine = JOBS.get(USER_JOBS.get(user_id, ""))
    free = shutil.disk_usage(cfg.DOWNLOAD_ROOT).free
    await message.reply_text(
        "📊 **Status**\n\n"
        f"• Your job: {'🟢 running' if mine else '⚪ none'}\n"
        f"• Active jobs: {len(JOBS)}  (max {cfg.MAX_CONCURRENT} at once)\n"
        f"• Free disk: {human(free)}\n"
        f"• Uptime: {duration(time.monotonic() - START_TIME)}"
    )


@app.on_message(filters.command("cancel"))
async def cancel_cmd(client, message):
    user_id = message.from_user.id if message.from_user else 0
    job = JOBS.get(USER_JOBS.get(user_id, ""))
    if job and job.task:
        job.task.cancel()
    else:
        await message.reply_text("ℹ️ You have no active download.")


@app.on_callback_query(filters.regex(r"^help$"))
async def help_callback(client, cq):
    await cq.message.edit_text(HELP_TEXT, reply_markup=back_keyboard())


@app.on_callback_query(filters.regex(r"^about$"))
async def about_callback(client, cq):
    await cq.message.edit_text(ABOUT_TEXT, disable_web_page_preview=True, reply_markup=back_keyboard())


@app.on_callback_query(filters.regex(r"^back$"))
async def back_callback(client, cq):
    await cq.message.edit_text(start_text(cq.from_user), reply_markup=main_keyboard())


@app.on_callback_query(filters.regex(r"^cancel:(\w+)$"))
async def cancel_callback(client, cq):
    job = JOBS.get(cq.matches[0].group(1))
    if not job:
        return await cq.answer("This job has already finished.", show_alert=False)
    if job.user_id != cq.from_user.id:
        return await cq.answer("Not your download.", show_alert=True)
    if job.task:
        job.task.cancel()
    await cq.answer("Cancelling...")


@app.on_message(filters.text & filters.regex(cfg.LINK_RE))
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


@app.on_message(
    filters.private & filters.text
    & ~filters.command(["start", "help", "about", "ping", "status", "cancel"])
    & ~filters.regex(cfg.LINK_RE)
)
async def unknown_text(client, message):
    await message.reply_text(
        "🤔 That doesn't look like a Mega link.\n\n"
        "Send a link like `https://mega.nz/file/XXXX#YYYY` or use /help."
    )


async def main():
    await app.set_bot_commands([
        BotCommand("start", "Welcome message"),
        BotCommand("help", "How to use the bot"),
        BotCommand("about", "About this bot"),
        BotCommand("status", "Your job, server load and uptime"),
        BotCommand("ping", "Check bot speed"),
        BotCommand("cancel", "Stop your running download"),
    ])
    logger.info("🚀 Bot started successfully!")
    await idle()


if __name__ == "__main__":
    shutil.rmtree(cfg.DOWNLOAD_ROOT, ignore_errors=True)
    cfg.DOWNLOAD_ROOT.mkdir(parents=True, exist_ok=True)
    app.run(main())
