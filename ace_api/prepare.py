"""Prepare the fixed upstream Python engine, native HTTP service and official web UI."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import tarfile
import tempfile
from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / ".runtime"
SOURCE = RUNTIME / "upstream"
BINARY = RUNTIME / "bin" / "acemusic"
REV = "54cc0996633b726a1d01c7cec9e05816ef9b758e"
TARBALL = "https://codeload.github.com/ACE-Music/ACE-Music-V1-Flash/tar.gz/" + REV
HASH = "fb9fdb3d8cde0018e1affbd7dfd6bf0d80306d93ed27ce91c18c5258636490a1"
HEAD = "# Modified by Moeary for ACE-Music-API. See THIRD_PARTY.md.\n"
PIN = {
    "lm_transformers.py": "1b244da1bb446cbadb6542ba941da98efa6074849805c464e4776ddf51061dd7",
    "worker.py": "40d8d6bc67f8f032254fc4cee568f9dfaceb6691ffff4ab820d15b9458789ae2",
}


def extract(path, target):
    if sha256(path.read_bytes()).hexdigest() != HASH:
        raise ValueError("Archive digest mismatch")
    prefix = "ACE-Music-V1-Flash-" + REV + "/"
    with tarfile.open(path, "r:gz") as src:
        for item in src:
            if item.isdir():
                continue
            if not item.isfile() or not item.name.startswith(prefix) or "\\" in item.name:
                raise ValueError("Unexpected archive member")
            dest = target / item.name[len(prefix) :]
            if not dest.resolve().is_relative_to(target.resolve()):
                raise ValueError("Archive path escaped the build tree")
            dest.parent.mkdir(exist_ok=True, parents=True)
            with src.extractfile(item) as inp, dest.open("xb") as out:
                shutil.copyfileobj(inp, out)


def adapted(name, raw):
    if sha256(raw).hexdigest() != PIN[name]:
        raise ValueError(f"Unexpected source hash for {name}")
    text = raw.decode()
    anchor = "enable_gpu_compatibility()\n"
    assert text.count(anchor) == 1
    text = text.replace(anchor, anchor + "from ... import _ace_accel\n_ace_accel.initialize()\n")
    if name == "lm_transformers.py":
        # Transformers 5.20.2 silently accepts cache= as an unused model kwarg.
        assert text.count("cache=cache, use_cache=True") == 2
        text = text.replace("cache=cache, use_cache=True", "past_key_values=cache, use_cache=True")
        text = text.replace(
            "position_ids=None, cache=None, **kwargs",
            "position_ids=None, past_key_values=None, **kwargs",
        )
        text = text.replace("            cache=cache,", "            past_key_values=past_key_values,")
        anchor = "        self.model.to(self.device)\n"
        assert text.count(anchor) == 1
        text = text.replace(anchor, anchor + "        _ace_accel.patch_lm(self.model, self.device)\n")
    elif name == "worker.py":
        anchor = "    device = select_device(args.device)\n"
        assert text.count(anchor) == 1
        text = text.replace(anchor, anchor + "    _ace_accel.patch_audio(device)\n")
    return (HEAD + text).encode()


RS = "src/crates/acemusic/src/daemon/api.rs"
RS_HASH = "f00d40396f2a5a38b265488736fd0027465fddc771b97d8dbdea53aeb4df3204"
RS_HEAD = "// Modified by Moeary: require a private key when launched via FastAPI.\n"
GUARD = """    if let Ok(key) = std::env::var("ACE_ENGINE_KEY") {
        let supplied = request
            .headers()
            .get("x-ace-engine")
            .and_then(|value| value.to_str().ok());
        if key.is_empty() || supplied != Some(key.as_str()) {
            return StatusCode::UNAUTHORIZED.into_response();
        }
    }
"""


def protect_http(src):
    path = src / RS
    raw = path.read_bytes()
    anchor = "async fn handler(State(app): State<Arc<App>>, request: Request) -> Response {\n"
    if sha256(raw).hexdigest() != RS_HASH or raw.decode().count(anchor) != 1:
        raise ValueError("Unexpected native service source")
    path.write_bytes((RS_HEAD + raw.decode().replace(anchor, anchor + GUARD)).encode())


def apply_changes(src):
    protect_http(src)
    folder = src / "acemusic" / "backend" / "pytorch"
    for name in PIN:
        path = folder / name
        path.write_bytes(adapted(name, path.read_bytes()))
    for original, dest in (("accelerator.py", "_ace_accel.py"), ("delta.py", "_ace_delta.py")):
        shutil.copyfile(Path(__file__).with_name(original), src / "acemusic" / dest)


def prepare(archive, source_only=False):
    RUNTIME.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=RUNTIME) as tmp:
        scratch = Path(tmp)
        if not archive:
            archive = scratch / "source.tar.gz"
            with urlopen(TARBALL, timeout=120) as resp, archive.open("xb") as out:
                shutil.copyfileobj(resp, out)
        tree = scratch / "source"
        extract(archive, tree)
        apply_changes(tree)
        if not SOURCE.exists():
            tree.rename(SOURCE)
        else:
            # A re-run may refresh the generated files, never unrelated checkout content.
            for child in tree.rglob("*"):
                if not child.is_file():
                    continue
                rel = child.relative_to(tree)
                dest = SOURCE / rel
                if dest.is_symlink() or not dest.resolve().is_relative_to(SOURCE.resolve()):
                    raise ValueError(f"Unsafe path {rel}")
                if dest.is_file() and dest.read_bytes() == child.read_bytes():
                    continue
                if dest.exists() and child.name not in {"_ace_accel.py", "_ace_delta.py"}:
                    raw = dest.read_bytes()
                    known = child.name in PIN and (
                        sha256(raw).hexdigest() == PIN[child.name] or raw.startswith(HEAD.encode())
                    )
                    if rel.as_posix() == RS:
                        known = sha256(raw).hexdigest() == RS_HASH or raw.startswith(RS_HEAD.encode())
                    if not known:
                        raise ValueError(f"Unexpected local change in {rel}")
                dest.parent.mkdir(exist_ok=True, parents=True)
                child.replace(dest)
        (RUNTIME / "source-revision").write_text(REV + "\n", encoding="ascii")
    if source_only:
        return
    env = os.environ.copy()
    target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / ".cache" / "cargo-target")).resolve()
    env["CARGO_TARGET_DIR"] = str(target)
    rust_bin = ROOT / ".pixi" / "envs" / "build" / "bin"
    env["PATH"] = str(rust_bin) + os.pathsep + env.get("PATH", "")
    if not (rust_bin / "cargo").exists() and not shutil.which("cargo"):
        raise RuntimeError("Run pixi install --locked -e build first")
    subprocess.run(
        ["cargo", "build", "--locked", "--release", "-p", "acemusic"], check=True, cwd=SOURCE, env=env
    )
    BINARY.parent.mkdir(exist_ok=True)
    shutil.copy2(target / "release" / "acemusic", BINARY.with_suffix(".new"))
    BINARY.with_suffix(".new").replace(BINARY)
    subprocess.run([BINARY, "--version"], check=True)
    (RUNTIME / "service-revision").write_text(REV + "\n", encoding="ascii")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, epilog="ACE Music https://acemusic.ai")
    p.add_argument("--archive", type=Path, help="Local copy of the pinned upstream tar.gz")
    p.add_argument("--source-only", action="store_true")
    opts = p.parse_args()
    prepare(opts.archive, opts.source_only)
