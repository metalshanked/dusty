"""Assemble the offline Python service for one desktop target."""

import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

DESKTOP = Path(__file__).resolve().parent
PROJECT = DESKTOP.parent
PYTHON = "3.13.14"
RELEASE = "20260728"
TARGETS = {
    "windows-x64": ("x86_64-pc-windows-msvc", "a091ab914f2b7d2dbc52e9cf4a225190f72709fc79a64ec44bc61ca4d2908a64"),
    "mac-arm64": ("aarch64-apple-darwin", "aa2a054f5e04bde63ae199e3bb6bbb634e457423efd294842deeb1299e7e5932"),
    "mac-x64": ("x86_64-apple-darwin", "aa73c37aebebe3b7264dce1e49923719ab0ac0fc590353adf393eee3e2041c18"),
}


def stage(target, output, *, voice):
    platform, digest = TARGETS[target]
    if output.exists():
        raise SystemExit(f"Choose an empty build destination. A previous build exists at {output}.")
    if not (PROJECT / "static/dist/main.js").is_file():
        raise SystemExit("Build the shared frontend with npm ci and npm run check at the project root.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        scratch = Path(temporary)
        payload = scratch / "backend"
        payload.mkdir()
        name = f"cpython-{PYTHON}%2B{RELEASE}-{platform}-install_only_stripped.tar.gz"
        url = f"https://github.com/astral-sh/python-build-standalone/releases/download/{RELEASE}/{name}"
        archive = scratch / "runtime.tgz"
        urllib.request.urlretrieve(url, archive)
        with archive.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != digest:
                raise RuntimeError("Unexpected Python runtime checksum")
        with tarfile.open(archive) as files:
            files.extractall(payload, filter="data")
        subprocess.run(["uv", "pip", "install", "--python-version", PYTHON, "--python-platform", platform,
                        "--target", str(payload / "deps"), "--link-mode", "copy",
                        "-r", str(DESKTOP / "requirements.lock")], check=True)
        for name in ["server.py", "robot.py", "maprender.py", "history.py", "suspects.py", "LICENSE", "NOTICE", "VOSK-LICENSE"]:
            shutil.copy2(PROJECT / name, payload / name)
        shutil.copy2(DESKTOP / "service.py", payload)
        if voice:
            subprocess.run([sys.executable, str(PROJECT / "tools/prepare_voice.py"),
                            str(payload / "static/voice/model.tar.gz")], check=True)
        shutil.copy2(PROJECT / "node_modules/three/LICENSE", payload / "THREE-LICENSE")
        # Electron starts service.py directly. Wheel console launchers can embed the build host's interpreter path.
        for name in ("bin", "Scripts"):
            launchers = payload / "deps" / name
            if launchers.is_dir():
                shutil.rmtree(launchers)
        for pattern in ("dusty/*.py", "static/*.js", "static/*.css", "static/*.html",
                        "static/camera-icons.svg", "static/models.json", "static/dist/**/*.js", "static/dist/**/*.js.map"):
            for source in PROJECT.glob(pattern):
                dest = payload / source.relative_to(PROJECT)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, dest)
        payload.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=TARGETS)
    parser.add_argument("--output", type=Path, default=DESKTOP / "build/backend")
    parser.add_argument("--typed-only", action="store_true", help="Omit the offline microphone model.")
    args = parser.parse_args()
    stage(args.target, args.output.resolve(), voice=not args.typed_only)
