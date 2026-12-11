import shutil
import time

from pyrogram import Client, filters
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from plugins import config as cfg
from plugins.utils import JOBS, START_TIME, USER_JOBS, duration, human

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

KNOWN_COMMANDS = ["start", "help", "about", "ping", "status", "cancel"]


def main_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("ℹ️ Help", callback_data="help"),
        InlineKeyboardButton("📄 About", callback_data="about"),
    ]])


def back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="back")]])


def start_text(user) -> str:
    name = user.first_name if user and user.first_name else "there"
    return START_TEXT.format(name=name)


@Client.on_message(filters.command("start"))
async def start_cmd(client, message):
    await message.reply_text(start_text(message.from_user), reply_markup=main_keyboard())


@Client.on_message(filters.command("help"))
async def help_cmd(client, message):
    await message.reply_text(HELP_TEXT, reply_markup=back_keyboard())


@Client.on_message(filters.command("about"))
async def about_cmd(client, message):
    await message.reply_text(ABOUT_TEXT, disable_web_page_preview=True, reply_markup=back_keyboard())


@Client.on_message(filters.command("ping"))
async def ping_cmd(client, message):
    t0 = time.monotonic()
    sent = await message.reply_text("🏓 Pinging...")
    ms = (time.monotonic() - t0) * 1000
    await sent.edit_text(f"🏓 **Pong!** `{ms:.0f} ms`")


@Client.on_message(filters.command("status"))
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


@Client.on_message(filters.command("cancel"))
async def cancel_cmd(client, message):
    user_id = message.from_user.id if message.from_user else 0
    job = JOBS.get(USER_JOBS.get(user_id, ""))
    if job and job.task:
        job.task.cancel()
    else:
        await message.reply_text("ℹ️ You have no active download.")


@Client.on_callback_query(filters.regex(r"^help$"))
async def help_callback(client, cq):
    await cq.message.edit_text(HELP_TEXT, reply_markup=back_keyboard())


@Client.on_callback_query(filters.regex(r"^about$"))
async def about_callback(client, cq):
    await cq.message.edit_text(ABOUT_TEXT, disable_web_page_preview=True, reply_markup=back_keyboard())


@Client.on_callback_query(filters.regex(r"^back$"))
async def back_callback(client, cq):
    await cq.message.edit_text(start_text(cq.from_user), reply_markup=main_keyboard())


@Client.on_message(
    filters.private & filters.text
    & ~filters.command(KNOWN_COMMANDS)
    & ~filters.regex(cfg.LINK_RE)
)
async def unknown_text(client, message):
    await message.reply_text(
        "🤔 That doesn't look like a Mega link.\n\n"
        "Send a link like `https://mega.nz/file/XXXX#YYYY` or use /help."
    )
