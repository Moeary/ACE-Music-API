"""Cross-check the packaged results and, optionally, a local Hugging Face snapshot."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def read(path):
    return json.loads(path.read_bytes())


def check(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main(snapshot=None):
    refs = read(ROOT / "docs/images.json")
    images = refs["images"]
    check(len(images) == 2, "Expected two published images")
    pinned = (ROOT / "compose.verified.yaml").read_text(encoding="utf-8")
    for backend, platform in (("ascend", "linux/arm64"), ("cuda", "linux/amd64")):
        (image,) = [i for i in images if i["backend"] == backend]
        ref = image["ref"]
        check(image["platform"] == platform, f"Wrong platform for {backend}")
        check(re.fullmatch(r"ghcr\.io/moeary/ace-music-api@sha256:[a-f0-9]{64}", ref), ref)
        check(f"  {backend}:\n    image: {ref}\n" in pinned, "Digest mismatch for " + backend)

    reference = read(HERE / "910c.json")
    records = HERE / "containers"
    order = ["jazz", "synth", "jazz"]
    for mode in ("standard", "graph", "fast"):
        runs = read(records / f"ascend-{mode}.json")
        gold = [r for r in reference if r["mode"] == mode]
        check([r["sample"] for r in runs] == order, "Invalid sample order")
        for run, original in zip(runs, gold, strict=True):
            check(run["backend"] == "ascend", "Wrong image backend")
            for key in ("mode", "order", "sample", "request", "music_tokens", "seconds", "sha256"):
                check(run[key] == original[key], f"{mode} run {run['order']} differs in {key}")
            check(
                0 < run["first_pcm_s"] <= run["complete_s"] <= run["download_included_s"],
                "Invalid event order",
            )
            if snapshot and mode != "standard":
                audio = snapshot / "examples" / f"910c-{mode}-{run['sample']}.flac"
                check(digest(audio) == run["sha256"], f"Unexpected audio in {audio.name}")
        seconds = median(r["complete_s"] for r in runs if r["sample"] == "jazz")
        print(f"910C image {mode:8}  3/3 matching FLAC hashes, jazz median {seconds:.3f} s")

    for machine, backend in (("6000d", "cuda"), ("910c", "ascend")):
        live = read(records / f"service-{machine}.json")
        rows = read(HERE / f"{machine}.json")
        jazz = next(r for r in rows if r["sample"] == "jazz" and r["mode"] == "graph")
        check(live["backend"] == backend and live["acceleration"] == "graph", machine)
        check(live["sha256"] == jazz["sha256"] and live["frames"] == 48000 * 8, machine)
        check(live["previous_score_bytes"] > 0, machine + " missing score")
        print(f"{machine} service  384000 frames, matching FLAC hash")

    for name in ("kernels", "kernels-scheduled"):
        traces = read(HERE / f"{name}.json")
        solve = "MatrixTriangularSolve"
        check(traces["standard"]["by_op"][solve]["count"] == 36, "Missing reference solves")
        check(solve not in traces["fast"]["by_op"], "Unexpected triangular solve")
        check(all(len(t["layers"]) == 24 for t in traces.values()), "Layer count")
        print(f"{name}  24 layers, 36 to 0 MatrixTriangularSolve calls")

    if snapshot:
        assets = read(ROOT / "ace_api/assets.json")
        check(read(snapshot / "assets.json") == assets, "Model manifest mismatch")
        for name, spec in assets["files"].items():
            path = snapshot / name
            check(path.stat().st_size == spec["bytes"] and digest(path) == spec["sha256"], name)
        print(f"Model snapshot  {len(assets['files'])} runtime files and 4 audio examples checked")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, help="Local model card snapshot including examples")
    main(parser.parse_args().snapshot)
