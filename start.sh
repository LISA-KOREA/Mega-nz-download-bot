#!/bin/sh
# Tiny health-check web server (for hosts that need an open $PORT), then the bot.
gunicorn -b "0.0.0.0:${PORT:-8080}" --workers 1 app:app &
exec python3 bot.py
