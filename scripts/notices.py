"""Collect licensing material from the packages in the image build stage."""

from __future__ import annotations

import json
import shutil
import tomllib
from hashlib import sha256
from pathlib import Path

ROOT = Path.cwd()
OUT = ROOT / ".notices"
SOURCE = ROOT / ".runtime/upstream"


def transfer(src, dest):
    if not src.is_dir():
        return
    for pattern in ("[Ll][Ii][Cc][Ee][Nn]*", "[Nn][Oo][Tt][Ii][Cc][Ee]*", "COPYING*", "COPYRIGHT*"):
        for file in src.glob(pattern):
            if file.is_file():
                dest.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(file, dest / file.name)
            elif file.is_dir():
                for sub in file.rglob("*"):
                    if sub.is_file() and not sub.is_symlink():
                        path = dest / sub.relative_to(src)
                        path.parent.mkdir(exist_ok=True, parents=True)
                        shutil.copyfile(sub, path)


def main():
    OUT.mkdir(exist_ok=True)
    cargo = Path.home() / ".cargo/registry/src"
    inventory = {}
    for package in tomllib.loads((SOURCE / "Cargo.lock").read_text())["package"]:
        label = package["name"] + "-" + package["version"]
        src = next(cargo.glob("*/" + label), None)
        if src is None:
            continue
        met = tomllib.loads((src / "Cargo.toml").read_text())["package"]
        inventory["rust/" + label] = {
            "license": met.get("license"),
            "repository": met.get("repository"),
            "authors": met.get("authors", []),
        }
        transfer(src, OUT / "rust" / label)
    if len(inventory) < 25:
        raise ValueError("Could not find Rust dependencies")
    conda = ROOT / ".pixi/envs/default/conda-meta"
    for rec in conda.glob("*.json"):
        p = json.loads(rec.read_bytes())
        if "name" not in p:
            continue
        label = p["name"] + "-" + p["version"] + "-" + p["build"]
        inventory["conda/" + label] = {k: p.get(k) for k in ("license", "sha256", "url")}
        src = Path(p.get("extracted_package_dir") or Path.home() / ".cache/rattler/cache/pkgs" / label)
        transfer(src / "info", OUT / "conda" / label)
    # The installed Python wheels retain their *.dist-info licenses in the final environment.
    inventory["upstream"] = {
        "license": "Apache-2.0",
        "license_sha256": sha256((SOURCE / "LICENSE").read_bytes()).hexdigest(),
    }
    (OUT / "inventory.json").write_text(json.dumps(inventory, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    main()
