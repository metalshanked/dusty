"""Replace a local Dusty downloads folder with a fully verified release from the same disk."""
import argparse
import hashlib
import re
import stat
from pathlib import Path
from tempfile import mkdtemp


def is_link(path: Path) -> bool:
    try:
        attrs = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(attrs.st_mode) or bool(getattr(attrs, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def verify(folder: Path) -> str:
    if not folder.is_dir() or is_link(folder):
        raise ValueError("Expected a regular release directory.")
    entries = list(folder.iterdir())
    if any(is_link(p) or not p.is_file() for p in entries):
        raise ValueError("The release folder must contain only regular files.")
    names = {p.name for p in entries}
    sources = [n for n in names if re.fullmatch(r"Dusty-\d+\.\d+\.\d+-source\.zip", n)]
    if len(sources) != 1:
        raise ValueError("Expected one versioned Dusty source ZIP.")
    prefix = sources[0].removesuffix("source.zip")
    assets = {prefix + suffix for suffix in ("source.zip", "docker-linux-amd64.tar.gz", "Windows-x64-Setup.exe",
                                               "mac-x64.zip", "mac-arm64.zip")}
    if names != assets | {"SHA256SUMS", "RELEASE-NOTES.md"}:
        raise ValueError("Release file list differs from the five downloads, checksums and notes.")
    seen = set()
    for line in (folder / "SHA256SUMS").read_text(encoding="ascii").splitlines():
        digest, sep, name = line.partition("  ")
        if not sep or name not in assets or name in seen or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("Unexpected entry in SHA256SUMS.")
        with (folder / name).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(f"Checksum mismatch for {name}.")
        seen.add(name)
    if seen != assets:
        raise ValueError("Missing checksum for a download.")
    return prefix.removeprefix("Dusty-").rstrip("-")


def promote(candidate: Path, current: Path) -> str:
    for path in (candidate, current):
        if is_link(path):
            raise ValueError("A release directory cannot be a link.")
    candidate, current = candidate.resolve(strict=True), current.resolve()
    if candidate.is_relative_to(current) or current.is_relative_to(candidate):
        raise ValueError("Choose separate release directories.")
    version = verify(candidate)
    lock = current.with_name("." + current.name + ".promoting")
    lock.mkdir()
    try:
        if current.exists():
            verify(current)
        swap = Path(mkdtemp(dir=current.parent, prefix=".dusty-release-"))
        previous = swap / "previous"
        try:
            if current.exists():
                current.rename(previous)
            try:
                candidate.rename(current)
            except OSError:
                if previous.exists():
                    previous.rename(current)
                raise
            if previous.exists():
                for download in previous.iterdir():
                    download.unlink()
                previous.rmdir()
        finally:
            # Preserve the old downloads if the operating system prevents rollback.
            if not previous.exists():
                swap.rmdir()
    finally:
        lock.rmdir()
    return version


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("current", type=Path)
    args = parser.parse_args()
    print(f"Dusty {promote(args.candidate, args.current)} is ready.")
