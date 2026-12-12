"""Download or verify the immutable BF16 runtime set for ACE Music v1 Flash."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path

ASSETS = json.loads(Path(__file__).with_name("assets.json").read_bytes())
UPSTREAM = ASSETS["repo"]
MIRROR = "Moear/ACE-Music-V1-Flash-Ascend"
MIRROR_REV = "479ecaf1b94b4cf2474ffe7bf695d169af53d0f3"
LICENSE = "https://huggingface.co/ACE-Music/ACE-Music-V1-Flash/blob/main/LICENSE"
CREDIT = "ACE Music https://acemusic.ai"


def default_root() -> Path:
    return Path(
        os.environ.get("ACE_WEIGHTS", Path.home() / "models" / "ACE-Music-V1-Flash")
    ).expanduser()


def valid(file: Path, rec: dict) -> bool:
    if not file.is_file() or file.stat().st_size != rec["bytes"]:
        return False
    with file.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest() == rec["sha256"]


def missing(root: Path) -> list[str]:
    return [name for name, rec in ASSETS["files"].items() if not valid(root / name, rec)]


def verify(root: Path):
    bad = missing(root)
    if bad:
        raise ValueError("Missing or incorrect model files: " + ", ".join(bad))


def download(root: Path, source="upstream", *, repair=False):
    from huggingface_hub import hf_hub_download

    root.mkdir(exist_ok=True, parents=True)
    pending = missing(root)
    conflicts = [n for n in pending if (root / n).exists()]
    if conflicts and not repair:
        raise ValueError(
            "Files differ from manifest. Check first and use --repair to replace: "
            + ", ".join(conflicts)
        )
    repo, rev = (UPSTREAM, ASSETS["revision"]) if source == "upstream" else (MIRROR, MIRROR_REV)
    if pending:
        print(f"{repo} at {rev}: {len(pending)} missing or invalid files", flush=True)
    # Validate before publishing each file to the runtime. Keep Hub partial downloads
    # in a dedicated local folder for resumption without a second 10 GB cache.
    work = root / ".ace-download"
    if work.is_symlink():
        raise ValueError("Unsafe download directory")
    for name in pending:
        dest = root / name
        if not dest.parent.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"Path leaves weights directory: {name}")
        path = Path(hf_hub_download(repo, name, revision=rev, local_dir=work))
        if not valid(path, ASSETS["files"][name]):
            raise ValueError(f"Downloaded file failed SHA256: {name}")
        dest.parent.mkdir(exist_ok=True, parents=True)
        if dest.exists() and not repair:
            if valid(dest, ASSETS["files"][name]):
                continue
            raise FileExistsError(dest)
        path.replace(dest)
        print(f"verified {name}", flush=True)
    verify(root)


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=f"{CREDIT} · {LICENSE}")
    parser.add_argument("--root", type=Path, default=default_root())
    parser.add_argument("--source", choices=["upstream", "mirror"], default="upstream")
    parser.add_argument("--verify", action="store_true", help="Offline SHA256 verification only")
    parser.add_argument("--repair", action="store_true", help="Replace files which fail verification")
    parser.add_argument(
        "--accept-license", action="store_true", help="Accept the model license including Exhibit A"
    )
    opts = parser.parse_args()
    if opts.verify:
        verify(opts.root)
    else:
        if not opts.accept_license and os.getenv("ACE_ACCEPT_LICENSE") != "1":
            parser.error(f"Read {LICENSE} and use --accept-license only if you agree")
        download(opts.root, opts.source, repair=opts.repair)
    print(f"{len(ASSETS['files'])} files verified at {opts.root}")


if __name__ == "__main__":
    main()
