"""Install the upstream Win-x64 release or start it on loopback. Never used by a seat."""
import argparse
import hashlib
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile

VERSION = "v1.0.2"
URL = ("https://github.com/INIT-SGGW/HackArena2.5-StereoTanks/releases/download/"
       f"{VERSION}/StereoTanks-{VERSION}-win-x64.zip")
SHA256 = "a7c5060eccc14b867d208ad0d77b57d284adb4eb4d1831fa92efc38095cf64a9"


def install(home: Path, archive: Path | None):
    if home.exists():
        raise SystemExit(f"Refusing to replace {home}. Choose a new --home.")
    home.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=home.parent) as staging:
        if not archive:
            archive = Path(staging) / "release.zip"
            print(f"Downloading {URL}", flush=True)
            with urllib.request.urlopen(URL, timeout=120) as src, archive.open("wb") as dst:
                shutil.copyfileobj(src, dst)
        with archive.open("rb") as src:
            actual = hashlib.file_digest(src, "sha256").hexdigest()
        if actual != SHA256:
            raise SystemExit(f"Bad archive SHA-256 {actual}. Expected {SHA256}.")
        target = Path(staging) / "game"
        with zipfile.ZipFile(archive) as z:
            z.extractall(target)
        target.rename(home)
    print(f"Installed StereoTanks {VERSION} under {home}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, required=True, help="external game directory")
    parser.add_argument("--install", action="store_true", help="download, verify and unpack, then exit")
    parser.add_argument("--archive", type=Path, help="already downloaded official ZIP")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--ticks", type=int, default=300)
    parser.add_argument("--interval", type=int, default=100, help="broadcast interval, ms")
    parser.add_argument("--seed", type=int, default=130)
    parser.add_argument("--replay", type=Path, help="new server replay file")
    args = parser.parse_args()
    home = args.home.resolve()
    if args.install:
        install(home, args.archive)
        return
    if platform.system() != "Windows":
        parser.error("This launcher targets the Windows x64 server.")
    if not 1 <= args.port <= 65535 or args.ticks < 1 or args.interval < 50:
        parser.error("Use a valid TCP port, positive ticks and interval >= 50 ms.")
    executable = home / "GameServer.exe"
    if not executable.is_file():
        parser.error("GameServer.exe missing. Run with --install first.")
    command = [str(executable), "--host", "127.0.0.1", "-p", str(args.port), "-n", "4",
               "-b", str(args.interval), "-t", str(args.ticks), "-s", str(args.seed)]
    if args.replay:
        replay = args.replay.resolve()
        if replay.exists():
            parser.error(f"{replay} exists. Choose a new replay path.")
        replay.parent.mkdir(parents=True, exist_ok=True)
        command += ["-r", "--replay-filepath", str(replay)]
    with subprocess.Popen(command, cwd=home, creationflags=subprocess.CREATE_NO_WINDOW) as server:
        try:
            raise SystemExit(server.wait())
        except KeyboardInterrupt:
            server.terminate()
            raise SystemExit(130)


if __name__ == "__main__":
    main()
