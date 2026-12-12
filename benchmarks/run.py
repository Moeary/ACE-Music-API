"""Measure identical local API requests on one warmed service. No credentials are saved."""

from __future__ import annotations

import argparse
import json
import os
import time
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import numpy as np
import soundfile as sf


def main():
    p = argparse.ArgumentParser(description=__doc__, epilog="ACE Music https://acemusic.ai")
    p.add_argument("--url", default="http://127.0.0.1:23765")
    p.add_argument("--token-file", type=Path, default=Path("data/api.token"))
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--compare", type=Path, help="Output directory from the standard run on this device")
    args = p.parse_args()
    if urlsplit(args.url).hostname not in {"localhost", "127.0.0.1", "::1"}:
        p.error("Forward the local service over SSH")
    args.out.mkdir(exist_ok=False, parents=True)
    key = os.getenv("ACE_API_TOKEN") or args.token_file.read_text().strip()
    prompts = json.loads((Path(__file__).with_name("prompts.json")).read_bytes())
    rows = []
    with httpx.Client(
        base_url=args.url, headers={"Authorization": "Bearer " + key}, trust_env=False, timeout=180
    ) as client:
        info = client.get("/v1/info").raise_for_status().json()
        if info["readiness"] != "ready" or info["queued"]:
            raise RuntimeError("Use an idle, warmed service")
        for i, label in enumerate(("jazz", "synth", "jazz"), 1):
            req = prompts[label]
            start = time.monotonic()
            job = client.post("/v1/generate", json=req).raise_for_status().json()
            events = []
            while time.monotonic() - start < 600:
                cursor = events[-1]["seq"] if events else 0
                page = (
                    client.get(job["links"]["events"], params={"since": cursor})
                    .raise_for_status()
                    .json()
                )
                events += page["events"]
                if len(page["events"]) == 256:
                    continue
                if page["status"] == "complete":
                    break
                if page["status"] in ("stopped", "paused", "failed"):
                    raise RuntimeError(page["status"])
                time.sleep(0.25)
            else:
                raise TimeoutError
            buf = client.get(job["links"]["result"]).raise_for_status().content
            elapsed = time.monotonic() - start
            audio = args.out / f"{i}-{label}.flac"
            audio.write_bytes(buf)
            pcm, sr = sf.read(audio)
            if sr != 48000 or pcm.shape != (48000 * req["duration"], 2) or not np.isfinite(pcm).all():
                raise ValueError("Unexpected or invalid output")
            music = next(e for e in events if e["event"] == "stage_end" and e["stage"] == "music")
            record = {
                "backend": info["backend"],
                "mode": info["acceleration"],
                "sample": label,
                "order": i,
                "request": req,
                "warmup_s": info["warmup_seconds"],
                "first_pcm_s": next(e["elapsed"] for e in events if e["event"] == "first_pcm"),
                "complete_s": events[-1]["elapsed"],
                "download_included_s": elapsed,
                "music_tokens": music["tokens"],
                "music_tokens_s": music["tokens"] / music["seconds"],
                "dit_s": sum(e["seconds"] for e in events if e["event"] == "dit"),
                "decoder_s": sum(e["seconds"] for e in events if e["event"] == "decoder"),
                "seconds": len(pcm) / sr,
                "sha256": sha256(buf).hexdigest(),
                "peak": float(abs(pcm).max()),
                "rms": float(np.sqrt(np.mean(pcm**2))),
            }
            if args.compare:
                ref = args.compare / audio.name
                a, ref_rate = sf.read(ref)
                if ref_rate != sr or a.shape != pcm.shape:
                    raise ValueError("Reference shape mismatch")
                error = float(np.sum((pcm - a) ** 2))
                record["identical_to_standard"] = ref.read_bytes() == buf
                record["pcm_snr_db"] = (
                    None if error == 0 else float(10 * np.log10(np.sum(a * a) / error))
                )
                record["pcm_cosine"] = float(np.sum(pcm * a) / np.linalg.norm(a) / np.linalg.norm(pcm))
            rows.append(record)
            print(label, record["complete_s"], record["sha256"], flush=True)
            (args.out / "results.json").write_text(json.dumps(rows, indent=2) + "\n")


if __name__ == "__main__":
    main()
