"""Exercise a running ACE Music service with a short original music request."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .weights import CREDIT


def main():
    p = argparse.ArgumentParser(description=__doc__, epilog=CREDIT)
    p.add_argument("--url", default="http://127.0.0.1:23765")
    p.add_argument("--token-file", type=Path, default=os.environ.get("ACE_API_TOKEN_FILE"))
    p.add_argument("--out", type=Path, default=Path("demo.flac"))
    p.add_argument("--seconds", type=float, default=8)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--timeout", type=int, default=900)
    p.add_argument("--abc", action="store_true")
    p.add_argument(
        "--caption",
        default="Instrumental. A mellow acoustic jazz trio, warm piano chords, "
        "a walking upright bass, brushed drums, 96 BPM, intimate and clear studio sound.",
    )
    opts = p.parse_args()
    parsed = urllib.parse.urlsplit(opts.url)
    if (
        parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
        or parsed.scheme != "http"
        or parsed.username
    ):
        p.error("Use the local HTTP port or an SSH loopback forward")
    if opts.out.exists() or (opts.abc and opts.out.with_suffix(".abc").exists()):
        p.error("Output already exists. Select another --out")
    key = os.getenv("ACE_API_TOKEN") if not opts.token_file else None
    if not key:
        key = (opts.token_file or Path(os.getenv("ACE_DATA", "data")) / "api.token").read_text().strip()
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    base = opts.url.rstrip("/")

    def call(path, data=None, raw=False):
        req = urllib.request.Request(
            base + path,
            data=json.dumps(data).encode() if data is not None else None,
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        )
        try:
            with client.open(req, timeout=180) as r:
                return r.read() if raw else json.load(r)
        except urllib.error.HTTPError as exc:
            raise SystemExit(
                f"HTTP {exc.code} on {path}: {exc.read(300).decode(errors='replace')}"
            ) from None

    end = time.monotonic() + opts.timeout
    while time.monotonic() < end:
        info = call("/v1/info")
        state = info["readiness"]
        if state == "ready":
            break
        if state == "failed":
            sys.exit("Check the worker logs")
        time.sleep(2)
    else:
        sys.exit("Engine readiness timed out")
    print(info["credit"], info["device"], info["acceleration"], flush=True)
    payload = {
        "caption": opts.caption,
        "duration": opts.seconds,
        "max_duration": opts.seconds,
        "seed": opts.seed,
        "abc": opts.abc,
    }
    job = call("/v1/generate", payload)
    links = job["links"]
    print(job["id"], flush=True)
    pos, recorded = 0, None
    while time.monotonic() < end:
        msg = call(links["events"] + "?since=" + str(pos))
        for event in msg["events"]:
            pos = event["seq"]
            if event["event"] in ("first_pcm", "stage_end", "error", "status"):
                print(
                    event["event"],
                    event.get("stage", event.get("status", "")),
                    round(event.get("elapsed", 0), 2),
                    event.get("message", ""),
                    flush=True,
                )
            if event["event"] == "audio":
                recorded = event["end"]
        if len(msg["events"]) == 256:
            continue
        if msg["status"] == "complete":
            break
        if msg["status"] in ("failed", "stopped", "paused"):
            sys.exit(msg["status"])
        time.sleep(0.6)
    else:
        sys.exit("Timed out. The job remains in the library.")
    data = call(links["result"], raw=True)
    if not data.startswith(b"fLaC") or not recorded:
        sys.exit("Invalid export")
    opts.out.parent.mkdir(exist_ok=True, parents=True)
    with opts.out.open("xb") as f:
        f.write(data)
    if opts.abc:
        score = call(links["score"], raw=True)
        with opts.out.with_suffix(".abc").open("xb") as f:
            f.write(score)
    print(opts.out, "seconds", recorded / 48000)


if __name__ == "__main__":
    main()
