import json
import sys
import tempfile
import time
from pathlib import Path

from plugins import config
from mega import Mega

EMIT_EVERY = 1.0  # seconds between progress events


def emit(**event):
    print(json.dumps(event), flush=True)


def make_progress():
    """Mega.pyFork calls progress_callback(done, total, name) after every chunk."""
    last = [0.0]

    def on_progress(done, total=None, name=None, *_, **__):
        now = time.monotonic()
        if now - last[0] < EMIT_EVERY and done != total:
            return None
        last[0] = now
        emit(type="progress", done=int(done), total=int(total) if total else None, name=name)
        return None  # never return False, that would cancel the transfer

    return on_progress


def main() -> int:
    url, dest = sys.argv[1], Path(sys.argv[2])
    dest.mkdir(parents=True, exist_ok=True)
    tempfile.tempdir = str(dest)

    try:
        mega = Mega()
        if config.MEGA_EMAIL and config.MEGA_PASSWORD:
            client = mega.login(config.MEGA_EMAIL, config.MEGA_PASSWORD)
        else:
            client = mega.login()

        try:
            info = client.get_public_url_info(url)
            emit(type="info", name=info.get("name"), size=info.get("size"))
        except Exception:
            pass

        path = client.download_url(url, str(dest), progress_callback=make_progress())
        emit(type="done", path=str(path))
        return 0
    except Exception as e:
        emit(type="error", message=str(e) or e.__class__.__name__)
        return 1


if __name__ == "__main__":
    sys.exit(main())
