"""Build an offline A/B player from the six published FLACs. Requires FFmpeg."""

from __future__ import annotations

import argparse
import array
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_SHA = "f65197904592f5aa091f0268206ac301ffb90a4c3c9f33b24ca04082d5d2aaef"
NAMES = ["river-cuda", "river-ascend"] + [
    f"910c-{mode}-{song}" for mode in ("graph", "fast") for song in ("jazz", "synth")
]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def levels(data):
    # Group both channels into 180 equal time intervals and display the RMS in each.
    pcm = subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-f", "flac", "-i", "pipe:0", "-f", "s16le", "pipe:1"],
        input=data,
        stdout=subprocess.PIPE,
        check=True,
    ).stdout
    samples = array.array("h", pcm)
    if sys.byteorder != "little":
        samples.byteswap()
    width = len(samples) // 180
    if width == 0:
        raise ValueError("Empty audio")
    powers = [sum(x * x for x in samples[i * width : (i + 1) * width]) for i in range(180)]
    maximum = max(powers)
    return [max(3, round(100 * (p / maximum) ** 0.5)) for p in powers]


def build(snapshot, output):
    checks = (snapshot / "SHA256SUMS").read_bytes()
    if sha(checks) != MANIFEST_SHA:
        raise ValueError("Use the full or examples-only v0.1.0 model card revision")
    expected = dict(line.split("  ", 1)[::-1] for line in checks.decode().splitlines() if line)
    files = {}
    for filename in [n + ".flac" for n in NAMES] + [
        "river-cuda.abc",
        "river-ascend.abc",
        "river36.json",
    ]:
        relative = "examples/" + filename
        data = (snapshot / relative).read_bytes()
        if sha(data) != expected[relative]:
            raise ValueError(f"SHA256 mismatch for {filename}")
        files[filename] = data
    for filename in ("index.html", "listen.css", "listen.js"):
        files[filename] = (ROOT / "examples" / filename).read_bytes().replace(b"\r\n", b"\n")
    for filename in ("LICENSE", "LICENSE-MODEL", "NOTICE"):
        files[filename] = (ROOT / filename).read_bytes()
    lyrics = json.loads(files["river36.json"])["lyrics"]
    verse, chorus = lyrics.removeprefix("[Verse]").split("[Chorus]")
    content = {
        "verse": verse.strip(),
        "chorus": chorus.strip(),
        "scores": [files[name + ".abc"].decode("utf-8") for name in NAMES[:2]],
        "peaks": {name: levels(files[name + ".flac"]) for name in NAMES},
    }
    files["audio-data.js"] = ("const audioData = " + json.dumps(content) + ";\n").encode()
    for name, prompt in json.loads((ROOT / "benchmarks/prompts.json").read_bytes()).items():
        files[name + ".json"] = (json.dumps(prompt, indent=2) + "\n").encode()
    files["SHA256SUMS"] = "".join(f"{sha(files[k])}  {k}\n" for k in sorted(files)).encode()
    with ZipFile(output, "x", compression=ZIP_STORED) as archive:
        for name, data in sorted(files.items()):
            info = ZipInfo("ACE-Music-examples/" + name, date_time=(2026, 12, 12, 0, 0, 0))
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)
    print(f"{output.name}  {sha(output.read_bytes())}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, epilog="ACE Music https://acemusic.ai")
    p.add_argument("snapshot", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    build(args.snapshot, args.output)
