"""Pack the pinned English Vosk model for same-origin delivery to the browser."""

import argparse
import gzip
import hashlib
from pathlib import Path, PurePosixPath
import shutil
import tarfile
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

MODEL = "vosk-model-small-en-us-0.15"
URL = f"https://alphacephei.com/vosk/models/{MODEL}.zip"
SHA256 = "30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498"


def prepare(output: Path, source: Path | None = None) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as scratch:
        folder = Path(scratch)
        original = source or folder / "model.zip"
        if source is None:
            with urlopen(URL, timeout=45) as download, original.open("wb") as local:
                shutil.copyfileobj(download, local)
        with original.open("rb") as model:
            if hashlib.file_digest(model, "sha256").hexdigest() != SHA256:
                raise ValueError("Unexpected English speech model checksum")
        packed = folder / "model.tar.gz"
        with ZipFile(original) as model, packed.open("wb") as target, gzip.GzipFile(
            filename="", fileobj=target, mode="wb", mtime=0
        ) as compressed, tarfile.open(mode="w", fileobj=compressed) as tar:
            for member in model.infolist():
                name = PurePosixPath(member.filename).relative_to(MODEL)
                info = tarfile.TarInfo(str(PurePosixPath("model") / name))
                if member.is_dir():
                    info.type = tarfile.DIRTYPE
                    info.mode = 0o755
                    tar.addfile(info)
                    continue
                info.size = member.file_size
                with model.open(member) as content:
                    tar.addfile(info, content)
        packed.replace(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--source", type=Path)
    options = parser.parse_args()
    prepare(options.output, options.source)
