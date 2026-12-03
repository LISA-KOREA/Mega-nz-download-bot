import json
import sys
import tempfile
from pathlib import Path

from plugins import config
from mega import Mega


def emit(**event):
    print(json.dumps(event), flush=True)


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

        path = client.download_url(url, dest_path=str(dest))
        emit(type="done", path=str(path))
        return 0
    except Exception as e:
        emit(type="error", message=str(e) or e.__class__.__name__)
        return 1


if __name__ == "__main__":
    sys.exit(main())
