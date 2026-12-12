"""Offline summary for the published measurements. Requires only Python 3."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from statistics import median

HERE = Path(__file__).parent


def summary(check):
    prompts = json.loads((HERE / "prompts.json").read_bytes())
    for device in ("6000d", "910c"):
        records = json.loads((HERE / f"{device}.json").read_bytes())
        print(device, "seconds, engine completion event. Jazz n=2, synth n=1.")
        for label in ("jazz", "synth"):
            subset = [x for x in records if x["sample"] == label]
            gold = [x for x in subset if x["mode"] == "standard"]
            ref = median(x["complete_s"] for x in gold)
            for mode in ("standard", "graph", "fast") if device == "910c" else ("standard", "graph"):
                rows = [x for x in subset if x["mode"] == mode]
                seconds = median(x["complete_s"] for x in rows)
                speed = median(x["music_tokens_s"] for x in rows)
                snr = rows[0]["pcm_snr_db"]
                match = "same bytes" if snr is None else f"SNR {snr:.2f} dB"
                print(
                    f"  {label:6} {mode:8} {seconds:6.3f} s  {ref / seconds:.2f}x  {speed:5.1f} tok/s  {match}"
                )
                if check:
                    assert len(rows) == (2 if label == "jazz" else 1)
                    assert len({x["sha256"] for x in rows}) == 1
                    for x in rows:
                        assert x["request"] == prompts[label]
                        assert x["seconds"] == prompts[label]["duration"] and x["peak"] <= 1
                        assert 0 < x["first_pcm_s"] <= x["complete_s"] <= x["download_included_s"]
                        if mode != "fast":
                            assert x["sha256"] == gold[0]["sha256"] and x["identical_to_standard"]
                        else:
                            assert math.isfinite(x["pcm_snr_db"]) and not x["identical_to_standard"]
    kernels = json.loads((HERE / "kernels.json").read_bytes())
    if check:
        assert kernels["standard"]["by_op"]["MatrixTriangularSolve"]["count"] == 36
        assert "MatrixTriangularSolve" not in kernels["fast"]["by_op"]
        assert all(len(k["layers"]) == 24 for k in kernels.values())
    for name, stats in kernels.items():
        print(f"{name} kernel sum {stats['duration_sum_ms']:.3f} ms, gaps {stats['gap_ms']:.3f} ms")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    summary(parser.parse_args().check)
