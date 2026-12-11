# Mega.nz Download Bot

<p align="center">
  <img src="https://lisa-korea.github.io/logo/logo.png" width="600"/>
</p>

A simple Telegram bot that downloads **Mega.nz file links** and sends the files back to the chat.

> Only **single file links** are supported. Folder links are not supported.

---

## ⚠️ Security Warning

This is a **public project**. If you fork it and push your credentials, **everyone can see your secrets**, including your `BOT_TOKEN`, `API_HASH` and Mega login.

- Never commit your `.env` file or the `.session` file (both are in `.gitignore`)
- Use **Heroku Config Vars**, a local `.env`, or a private fork to keep credentials safe
- If a token is ever leaked, revoke it in [@BotFather](https://t.me/botfather) and create a new one

---

## ✨ Features

- 📊 Live progress bar for download (real Mega.pyFork progress) and upload (speed + ETA)
- 🛑 Cancel any running download with /cancel or the Cancel button
- ✂️ Files bigger than 1.9 GB are auto-split into parts (`.001`, `.002`, ...)
- 📦 `.zip` files are auto-extracted before sending
- 🔗 Send up to 3 Mega links in one message
- 🔒 Optional user allowlist, size limits and disk-space checks
- ⚠️ Clear, friendly error messages

## 🤖 Bot Commands

```
/start — welcome message
/help — how to use the bot
/about — about the bot
/status — your job, server load and uptime
/ping — check bot speed
/cancel — stop your running download
```

---

## 🚀 Setup

**Requirements**

- Python **3.10 or newer** (3.12 recommended). Uses [Mega.pyFork](https://github.com/LISA-KOREA/Mega.pyFork) with its `[telegram]` extra
- Bot token from [@BotFather](https://t.me/botfather)
- `API_ID` and `API_HASH` from [my.telegram.org](https://my.telegram.org)

**Install and run**

```bash
git clone <your-repo-url>
cd <your-repo-folder>
pip install -r requirements.txt
cp .env.example .env
python bot.py
```

Run the tests (no extra packages needed): `python -m unittest discover -s tests`

Edit `.env` before starting, and always run the bot from the project folder.

## 🔧 Environment Variables

| Variable | Required | Default | Description |
|---|---|---|---|
| `API_ID` | yes | | Get it from [my.telegram.org](https://my.telegram.org) |
| `API_HASH` | yes | | Get it from [my.telegram.org](https://my.telegram.org) |
| `BOT_TOKEN` | yes | | Get it from [@BotFather](https://t.me/botfather) |
| `MEGA_EMAIL` | no | empty | Only needed for a bigger Mega transfer quota |
| `MEGA_PASSWORD` | no | empty | Only needed for a bigger Mega transfer quota |
| `ALLOWED_USERS` | no | empty | Comma-separated Telegram user IDs. Empty means everyone |
| `MAX_CONCURRENT` | no | 2 | Jobs running at the same time |
| `MAX_DOWNLOAD_GB` | no | 10 | Files larger than this are refused |
| `MAX_EXTRACT_GB` | no | 10 | Zips larger than this are not extracted |
| `MAX_FILES` | no | 50 | Maximum files sent per link |
| `MIN_FREE_GB` | no | 2 | Minimum free disk space to start a job |

Public links do not need a Mega email or password.

## 📁 Project Structure

```
bot.py                creates the Client and runs the bot
plugins/
  __init__.py
  config.py           settings loaded from .env
  utils.py            shared job state (Job, cancel event) and UI helpers
  helpers.py          pure helpers: safe names, error messages, safe zip extraction
  command.py          commands and buttons
  downloader.py       link handler, download (Mega.pyFork), extract, split, upload
tests/                offline unit tests
start.sh              Docker entrypoint (health-check web server + bot)
```

---

## 💖 Donation

<details>
<summary><b>Click to open donation details</b></summary>

### Support This Project

Maintaining and improving this project takes time and resources. If you find this repository helpful or use it in your own projects, consider supporting its development. Your contributions, no matter how small, help keep the project alive and evolving.

### Payment Methods

- **UPI / GPay / Paytm / PhonePe**
- **Cryptocurrency**: Bitcoin, Tron (TRC20)

### Payment Details

- **UPI ID**: `pdi@ptyes`
- **Bitcoin**: `1NghD6YsXi9PFvGAjtJEt19fKte7EsuoG8`
- **Tron (TRC20)**: `UQDaTKcHSXzreSR3yMFnmW3XRee7clB23li8JEvmJWpg3nad`
- **Binance Pay ID**: `797666280`

### Why Donate?

- To support ongoing development and new features
- To help cover infrastructure and hosting costs
- To keep the project open-source and free for everyone

### Contact

If you have any questions or would like to sponsor this project in another way, reach out to **[@JOBIN_JUSTIN](https://t.me/JOBIN_JUSTIN)** on Telegram.

</details>

---

## 🌐 My Community

- YouTube Channel: [Telegram Bots 🤖](https://youtube.com/@NTBOT?feature=shared)
- Telegram Channel: [NT Bots ❤️‍🩹](https://t.me/NT_BOT_CHANNEL)
- Telegram Group: [NT Bots Support 🎗️](https://t.me/NT_BOTS_SUPPORT)
- My Telegram Id: [Lisa 👑](https://t.me/LISA_FAN_LK)
