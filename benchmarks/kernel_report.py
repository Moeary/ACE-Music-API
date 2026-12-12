"""Summarize one 200-frame ACE DiT kernel_details.csv, with no external dependencies."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from decimal import Decimal
from hashlib import sha256
from pathlib import Path


def us(value):
    return int(Decimal(value.strip() or "0") * 1000)


def report(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    stream = {row["Stream ID"] for row in rows}
    if len(stream) != 1:
        raise ValueError("Expected a single captured forward on one stream")
    start = min(us(row["Start Time(us)"]) for row in rows)
    cursor = start
    gaps = []
    durations = Counter()
    count = Counter()
    cores = Counter()
    wait = 0
    layers = []
    layer = defaultdict(int)
    for row in sorted(rows, key=lambda r: us(r["Start Time(us)"])):
        ts, duration = us(row["Start Time(us)"]), us(row["Duration(us)"])
        wait += us(row["Wait Time(us)"])
        shape = row["Input Shapes"].strip('"')
        op, core = row["Type"], row["Accelerator Core"]
        if ts > cursor:
            gaps.append(ts - cursor)
        cursor = max(cursor, ts + duration)
        count[op] += 1
        durations[op] += duration
        cores[core] += duration
        layer["duration"] += duration
        layer["kernels"] += 1
        if op == "MatrixTriangularSolve":
            layer["solve"] += 1
        if op == "FlashAttentionScore":
            if shape.startswith("1,8,276,256;"):
                layer["full"] += 1
            else:
                layer["read"] += 1
        if op == "MatMulV2" and shape == "276,6144;2048,6144":
            layers.append(
                {
                    "index": len(layers),
                    "kind": "full" if layer["full"] else "linear",
                    "read": layer["read"],
                    "solve": layer["solve"],
                    "kernels": layer["kernels"],
                    "sum_ms": layer["duration"] / 1e6,
                }
            )
            layer.clear()
    if len(layers) != 24:
        raise ValueError("Expected 24 FFN down projections for the 276-token trace")
    return {
        "file_sha256": sha256(path.read_bytes()).hexdigest(),
        "stream": next(iter(stream)),
        "rows": len(rows),
        "envelope_ms": (cursor - start) / 1e6,
        "busy_union_ms": (cursor - start - sum(gaps)) / 1e6,
        "gap_ms": sum(gaps) / 1e6,
        "gap_count": len(gaps),
        "max_gap_ms": max(gaps, default=0) / 1e6,
        "duration_sum_ms": sum(durations.values()) / 1e6,
        "wait_sum_ms": wait / 1e6,
        "duration_plus_wait_ms": (sum(durations.values()) + wait) / 1e6,
        "core_ms": {k: v / 1e6 for k, v in cores.most_common()},
        "by_op": {k: {"ms": v / 1e6, "count": count[k]} for k, v in durations.most_common()},
        "layers": layers,
        "post_ms": layer["duration"] / 1e6,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("standard", type=Path)
    cli.add_argument("fast", type=Path)
    args = cli.parse_args()
    print(json.dumps({k: report(path) for k, path in vars(args).items()}, indent=2))
