
# ©️ LISA-KOREA | @LISA_FAN_LK | NT_BOT_CHANNEL | LISA-KOREA/Mega-nz-download-bot

import logging
import shutil

from pyrogram import Client, idle
from pyrogram.types import BotCommand

from plugins import config as cfg

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger("MegaBot")

app = Client(
    cfg.SESSION_NAME,
    api_id=cfg.API_ID,
    api_hash=cfg.API_HASH,
    bot_token=cfg.BOT_TOKEN,
    plugins=dict(root="plugins"),
)


async def main():
    await app.start()

    try:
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

    finally:
        await app.stop()


if __name__ == "__main__":
    shutil.rmtree(cfg.DOWNLOAD_ROOT, ignore_errors=True)
    cfg.DOWNLOAD_ROOT.mkdir(parents=True, exist_ok=True)

    app.run(main())
