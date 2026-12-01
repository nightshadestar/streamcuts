"""Start the StreamCuts web server or set its LAN PIN from the local console."""
import argparse
import getpass
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "backend"))
os.environ.setdefault("SHARKYCLIPS_HOME", str(Path.home() / ".streamcuts"))


def main():
    parser = argparse.ArgumentParser(description="StreamCuts")
    parser.add_argument("--lan", action="store_true", help="Listen on the local network.")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--set-pin", action="store_true", help="Set the LAN PIN or password.")
    args = parser.parse_args()
    if args.set_pin:
        from sharkyclips import lanauth
        lanauth.set_secret(getpass.getpass("LAN PIN or password: "))
        print("LAN access password saved.")
        return
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            parser.error(f"{tool} is missing from PATH. Install the full FFmpeg build first.")
    import uvicorn
    uvicorn.run("sharkyclips.web.stream:app", host="0.0.0.0" if args.lan else "127.0.0.1",
                port=args.port, proxy_headers=False)


if __name__ == "__main__":
    main()
