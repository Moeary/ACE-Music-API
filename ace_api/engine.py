"""Lifecycle of a private, authenticated native ACE Music service."""

from __future__ import annotations

import asyncio
import logging
import os
import platform
import secrets
import signal
import socket
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from . import prepare
from .weights import verify

LOG = logging.getLogger("uvicorn.error")


@dataclass(frozen=True)
class Settings:
    backend: str
    acceleration: str
    weights: Path
    data: Path

    @classmethod
    def create(cls, backend, acceleration, weights, data):
        if backend == "auto":
            backend = {"aarch64": "ascend", "x86_64": "cuda"}.get(platform.machine().lower())
        if backend not in {"ascend", "cuda"}:
            raise ValueError("Expected Linux x86_64 CUDA or Linux aarch64 Ascend")
        if acceleration not in {"standard", "graph", "fast"}:
            raise ValueError("Unknown acceleration preset")
        if acceleration == "fast" and backend != "ascend":
            raise ValueError("fast uses the Ascend audio kernel. Select graph or standard on CUDA.")
        weights, data = (Path(p).expanduser().resolve() for p in (weights, data))
        if data.is_relative_to(weights) or weights.is_relative_to(data):
            raise ValueError("Use separate non-overlapping model and song directories")
        return cls(backend, acceleration, weights, data)

    @property
    def device(self):
        return "npu:0" if self.backend == "ascend" else "cuda:0"


def private_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Engine:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.key = secrets.token_hex(32)
        self.state = "verifying"
        self.client = None
        self.task = None
        self.proc = None
        self.snapshot = {}
        self.started = time.monotonic()

    async def start(self):
        self.task = asyncio.create_task(self._supervise())

    async def _supervise(self):
        s = self.settings
        try:
            # The guard is part of the compiled service, not an upstream CLI flag.
            marker = prepare.RUNTIME / "service-revision"
            if (
                not prepare.BINARY.is_file()
                or not marker.is_file()
                or marker.read_text(encoding="ascii").strip() != prepare.REV
            ):
                raise RuntimeError("Run 'pixi run prepare' to build the pinned service")
            await asyncio.to_thread(verify, s.weights)
            self.state = "starting"
            home = s.data / "home"
            songs = s.data / "songs"
            for d in (home, songs):
                d.mkdir(mode=0o700, parents=True, exist_ok=True)
            port = private_port()
            env = os.environ.copy()
            for k in list(env):
                if k.startswith(("ACE_API_", "HF_TOKEN", "AWS_", "GITHUB_", "GH_TOKEN")):
                    del env[k]
            env.update(
                HOME=str(home),
                XDG_CONFIG_HOME=str(home / "config"),
                XDG_STATE_HOME=str(home / "state"),
                XDG_DATA_HOME=str(home / "data"),
                XDG_CACHE_HOME=str(home / "cache"),
                ACEMUSIC_PYTHON=sys.executable,
                ACEMUSIC_AUTO_CONFIG="0",
                ACEMUSIC_COMPILE="0",
                ACEMUSIC_DECODER_HALF="0",
                PYTHONPATH=str(prepare.SOURCE),
                PYTHONDONTWRITEBYTECODE="1",
                PYTHONUNBUFFERED="1",
                TORCH_DEVICE_BACKEND_AUTOLOAD="0",
                TOKENIZERS_PARALLELISM="false",
                HF_HUB_OFFLINE="1",
                HF_HUB_DISABLE_TELEMETRY="1",
                ACE_ENGINE_KEY=self.key,
                ACE_BACKEND=s.backend,
                ACE_ACCELERATION=s.acceleration,
            )
            args = [
                prepare.BINARY,
                "serve",
                "--port",
                str(port),
                "--models",
                s.weights,
                "--out",
                songs,
                "--backend",
                "pytorch",
                "--lm-backend",
                "transformers",
                "--audio-device",
                s.device,
                "--lm-device",
                s.device,
                "--target",
                s.weights / "lm",
            ]
            self.proc = await asyncio.create_subprocess_exec(
                *map(str, args),
                cwd=prepare.SOURCE,
                env=env,
                stdin=asyncio.subprocess.DEVNULL,
                start_new_session=True,
            )
            base = f"http://127.0.0.1:{port}"
            timeout = httpx.Timeout(150.0, connect=2.0)
            self.client = httpx.AsyncClient(
                base_url=base,
                headers={"x-ace-engine": self.key},
                trust_env=False,
                timeout=timeout,
                limits=httpx.Limits(max_connections=24, max_keepalive_connections=12),
            )
            async with httpx.AsyncClient(base_url=base, trust_env=False, timeout=3) as probe:
                for _ in range(150):
                    self._alive()
                    try:
                        res = await probe.get("/api/info")
                    except httpx.ConnectError:
                        await asyncio.sleep(0.2)
                        continue
                    if res.status_code != 401:
                        raise RuntimeError(
                            "Internal service did not require its private key. Rebuild with prepare."
                        )
                    break
                else:
                    raise RuntimeError("Internal service did not start")
            while True:
                self._alive()
                info = (await self.client.get("/api/info")).raise_for_status().json()
                self.snapshot = info
                self.state = info["readiness"]
                if self.state == "failed":
                    raise RuntimeError("Model startup failed, see worker log")
                if self.state == "ready":
                    if info.get("audio_device") != s.device or info.get("lm_backend") != "transformers":
                        raise RuntimeError("Unexpected device or language model backend")
                    LOG.info("ACE Music ready on %s (%s)", s.device, s.acceleration)
                    await self.proc.wait()
                    raise RuntimeError("Internal process stopped")
                await asyncio.sleep(0.75)
        except Exception:
            self.state = "failed"
            LOG.exception("ACE Music could not run")
            await self._terminate()

    def _alive(self):
        if self.proc.returncode is not None:
            raise RuntimeError(f"Native service exited with status {self.proc.returncode}")

    async def _terminate(self):
        if self.proc is not None and self.proc.returncode is None:
            try:
                if self.client is not None:
                    await self.client.post("/api/shutdown", json={}, timeout=4)
                await asyncio.wait_for(self.proc.wait(), timeout=18)
            except (TimeoutError, httpx.HTTPError):
                for sig in (signal.SIGTERM, signal.SIGKILL):
                    if self.proc.returncode is not None:
                        break
                    try:
                        os.killpg(self.proc.pid, sig)
                        await asyncio.wait_for(self.proc.wait(), timeout=8)
                    except (TimeoutError, ProcessLookupError):
                        continue
        if self.client is not None:
            await self.client.aclose()

    async def stop(self):
        if self.task is not None:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        await self._terminate()
