"""Local API at /v1 and the bundled upstream editor at /."""

from __future__ import annotations

import asyncio
import json
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi import Path as RoutePath
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.security import HTTPBearer

from . import __version__, prepare
from .guard import Guard
from .schemas import Generate, Job, Retake
from .weights import ASSETS, CREDIT, LICENSE

STATIC = Path(__file__).with_name("web")
ID = r"[0-9a-f]{32}"
JobID = Annotated[str, RoutePath(pattern=f"^{ID}$")]
TERMINAL = {"complete", "stopped", "paused", "failed"}
NATIVE_ASSETS = frozenset(
    (
        "app.js",
        "stage-timeline.js",
        "profile.js",
        "i18n.js",
        "locale.js",
        "translations.js",
        "score.js",
        "score-worker.js",
        "player.js",
        "worklet.js",
        "style.css",
        "examples.json",
        "prompts.js",
        "abcjs.js",
        "logo.jpg",
    )
)
GET_NATIVE = re.compile(
    rf"api/(?:identity|info|startup|launch|service/config|settings|prompts|library|cover|desktop|"
    rf"sessions(?:/{ID}(?:/(?:wav|flac|mp3|events|cover|pcm))?)?)"
)
POST_NATIVE = re.compile(
    rf"api/(?:prompts|library(?:/upload)?|sessions(?:/{ID}/(?:metrics|song|pause|resume|stop|retake|cover))?)"
)
FORWARD = {"content-type", "content-length", "range", "if-none-match", "x-filename", "x-workspace"}
RETURN = {
    "content-type",
    "content-length",
    "content-disposition",
    "accept-ranges",
    "content-range",
    "etag",
    "last-modified",
    "cache-control",
    "x-page-version",
}
ABOUT = """[ACE Music](https://acemusic.ai) · [Community license](https://huggingface.co/ACE-Music/ACE-Music-V1-Flash/blob/main/LICENSE)

Personal loopback deployment. Present a Bearer token. Submit a song, follow its events and retrieve the audio.
The upstream editor uses the same queue and song library. Running a hosted music generation API for others
requires separate authorization under §4.3 of the model agreement.
"""


def template(name):
    return (STATIC / name).read_text(encoding="utf-8")


def editor(html: str) -> str:
    # Preserve the official assets and translations. Runtime choices are fixed by Pixi.
    head = """<!-- Adapted for local deployment by Moeary -->
    <link rel="stylesheet" href="/_ace/editor.css">
    <script src="/_ace/editor.js" defer></script>"""
    tools = """<a class="ace-doc" href="/docs" id="ace-api">API</a>"""
    return (
        html.replace("</head>", head + "</head>", 1)
        .replace('<div class="top-right">', '<div class="top-right">' + tools, 1)
        .replace(
            'name="concurrency" type="number" min="1" max="4"',
            'name="concurrency" type="number" min="1" max="1" readonly',
        )
    )


def create_app(engine, token: str | None):
    @asynccontextmanager
    async def lifespan(app):
        await engine.start()
        try:
            yield
        finally:
            await engine.stop()

    app = FastAPI(
        title="ACE Music API",
        version=__version__,
        description=ABOUT,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
    )
    app.add_middleware(Guard, token=token)
    v1 = APIRouter(prefix="/v1", dependencies=[Depends(HTTPBearer(auto_error=False))])

    @app.exception_handler(RequestValidationError)
    async def validation(req, exc):
        details = [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        return JSONResponse({"error": "Invalid request", "detail": details}, status_code=422)

    @app.exception_handler(httpx.RequestError)
    async def offline(req, exc):
        code = 504 if isinstance(exc, httpx.TimeoutException) else 503
        return JSONResponse({"error": "Engine temporarily unavailable"}, status_code=code)

    def client():
        if engine.client is None or engine.state in {"verifying", "starting", "failed"}:
            raise HTTPException(503, f"Engine {engine.state}")
        return engine.client

    async def obj(path, data=None, params=None):
        api = client()
        r = await api.get(path, params=params) if data is None else await api.post(path, json=data)
        if r.is_error:
            try:
                detail = r.json().get("error", "Request rejected")
            except (ValueError, AttributeError):
                detail = "Request rejected"
            raise HTTPException(r.status_code, detail)
        return r.json()

    async def relay(request, path, *, body=None, download=None):
        api = client()
        headers = {k: v for k, v in request.headers.items() if k.lower() in FORWARD}
        headers["accept-encoding"] = "identity"
        if request.method == "POST" and body is None:
            body = request.stream()
        upstream = api.build_request(
            request.method,
            "/" + path,
            content=body,
            headers=headers,
            params=request.query_params.multi_items() if download is None else None,
        )
        res = await api.send(upstream, stream=True)
        outgoing = {k: v for k, v in res.headers.items() if k.lower() in RETURN}
        if download and res.is_success:
            outgoing["content-disposition"] = f'attachment; filename="{download}"'
        if not path and res.is_success:
            try:
                raw = (await res.aread()).decode("utf-8")
            finally:
                await res.aclose()
            return HTMLResponse(
                editor(raw), headers={"x-page-version": outgoing.get("x-page-version", "")}
            )

        async def chunks():
            try:
                async for piece in res.aiter_bytes():
                    yield piece
            finally:
                await res.aclose()

        return StreamingResponse(chunks(), status_code=res.status_code, headers=outgoing)

    @app.get("/health", tags=["Service"])
    async def health():
        """Liveness. Check ready before submitting work."""
        return {"status": engine.state, "ready": engine.state == "ready", "version": __version__}

    @v1.get("/info", tags=["Service"])
    async def info():
        """Runtime, queue and license. Does not expose local paths or model credentials."""
        s = engine.settings
        data = engine.snapshot
        if engine.state == "ready":
            data = await obj("/api/info")
        return {
            "name": "ACE Music v1 Flash",
            "credit": CREDIT,
            "license": LICENSE,
            "version": __version__,
            "model": ASSETS["repo"],
            "revision": ASSETS["revision"],
            "source_revision": prepare.REV,
            "backend": s.backend,
            "device": s.device,
            "acceleration": s.acceleration,
            "precision": "BF16",
            "runtime": "pytorch/transformers",
            "readiness": engine.state,
            "queued": len(data.get("queued") or []),
            "warmup_seconds": data.get("warmup_seconds"),
            "sample_rate": 48000,
            "channels": 2,
            "max_seconds": 600,
            "max_batch": 8,
            "formats": ["flac", "wav", "mp3"],
            "sampling_defaults": data.get("sampling_defaults"),
            "auth": "bearer" if token else "loopback",
        }

    @v1.post("/generate", status_code=202, tags=["Songs"])
    async def generate(body: Generate, response: Response) -> Job:
        """Queue one or more songs. Each ID works in the editor and both APIs."""
        if engine.state != "ready":
            raise HTTPException(503, f"Engine {engine.state}")
        data = await obj("/api/sessions", body.model_dump(exclude_none=True))
        job = Job.parse(data)
        response.headers["location"] = job.links["self"]
        return job

    @v1.get("/jobs", tags=["Songs"])
    async def history(offset: int = Query(0, ge=0), q: str = Query("", max_length=256)):
        """Browse the shared local library, newest first."""
        return await obj("/api/sessions", params={"offset": offset, "q": q, "sort": "newest"})

    @v1.get("/jobs/{job_id}", tags=["Songs"])
    async def job(job_id: JobID) -> Job:
        return Job.parse(await obj(f"/api/sessions/{job_id}"))

    @v1.get("/jobs/{job_id}/events", tags=["Songs"])
    async def events(job_id: JobID, since: int = Query(0, ge=0), stream: bool = False):
        """Poll by sequence number, or stream server-sent events until a terminal state."""
        path = f"/api/sessions/{job_id}/events"
        data = await obj(path, params={"since": since})
        if not stream:
            return data

        async def sse():
            cursor = since
            batch = data
            while True:
                rows = batch["events"]
                for item in rows:
                    cursor = item["seq"]
                    yield f"id: {cursor}\ndata: {json.dumps(item, ensure_ascii=False)}\n\n"
                if batch["status"] in TERMINAL and len(rows) < 256:
                    yield f"event: end\ndata: {json.dumps({'status': batch['status']})}\n\n"
                    return
                if len(rows) < 256:
                    await asyncio.sleep(0.6)
                batch = await obj(path, params={"since": cursor})

        return StreamingResponse(
            sse(), media_type="text/event-stream", headers={"x-accel-buffering": "no"}
        )

    @v1.get(
        "/jobs/{job_id}/result",
        tags=["Songs"],
        response_class=Response,
        responses={200: {"content": {mime: {} for mime in ("audio/flac", "audio/wav", "audio/mpeg")}}},
    )
    async def result(request: Request, job_id: JobID, format: Literal["flac", "wav", "mp3"] = "flac"):
        """Fetch the current export. Paused and stopped songs may have partial audio."""
        data = await obj(f"/api/sessions/{job_id}")
        if data["status"] not in {"complete", "paused", "stopped"} or not data["options"].get(
            "music", True
        ):
            raise HTTPException(409, "Audio not available. Check the job status and events.")
        return await relay(request, f"api/sessions/{job_id}/{format}", download=f"{job_id}.{format}")

    @v1.get(
        "/jobs/{job_id}/score",
        tags=["Songs"],
        response_class=Response,
        responses={200: {"content": {"text/plain": {}}}},
    )
    async def score(job_id: JobID):
        """Download a completed ABC score. Some builds emit cumulative abc without abc_final."""
        source = f"/api/sessions/{job_id}"
        item = await obj(source)
        if item["status"] not in {"complete", "paused", "stopped"}:
            raise HTTPException(409, "The score is still being written or the job failed")
        text = item["options"].get("score") or ""
        cursor = 0
        while True:
            page = await obj(source + "/events", params={"since": cursor})
            for ev in page["events"]:
                if ev["seq"] <= cursor:
                    raise HTTPException(502, "Invalid engine event order")
                cursor = ev["seq"]
                if ev["event"] in {"abc", "abc_final"} and ev.get("text"):
                    text = ev["text"]
            if len(page["events"]) < 256:
                break
        if not text:
            raise HTTPException(
                404, "This song has no ABC score. Enable abc in the generation request."
            )
        return Response(
            text,
            media_type="text/plain; charset=utf-8",
            headers={"content-disposition": f'attachment; filename="{job_id}.abc"'},
        )

    @v1.post("/jobs/{job_id}/retake", status_code=202, tags=["Songs"])
    async def retake(job_id: JobID, body: Retake) -> Job:
        """Keep a section and create a new continuation. The source stays in the library."""
        return Job.parse(
            await obj(f"/api/sessions/{job_id}/retake", body.model_dump(exclude_none=True))
        )

    @v1.post("/jobs/{job_id}/{action}", tags=["Songs"])
    async def control(job_id: JobID, action: Literal["pause", "resume", "cancel", "stop"]) -> Job:
        """Pause, resume or stop. Cancel is an alias for stop and keeps any completed audio."""
        op = "stop" if action == "cancel" else action
        return Job.parse(await obj(f"/api/sessions/{job_id}/{op}", {}))

    app.include_router(v1)

    @app.get("/docs", include_in_schema=False)
    async def docs():
        return HTMLResponse(template("docs.html"))

    @app.get("/login", include_in_schema=False)
    async def login(failed: bool = False):
        if not token:
            return HTMLResponse(template("docs.html"))
        return HTMLResponse(template("login.html").replace("{{failed}}", "" if failed else "hidden"))

    @app.get("/license", include_in_schema=False)
    async def license_text():
        return FileResponse(prepare.ROOT / "LICENSE-MODEL", media_type="text/plain; charset=utf-8")

    @app.get("/_ace/{asset}", include_in_schema=False)
    async def assets(asset: str):
        if asset not in {"app.css", "editor.css", "editor.js", "console.js", "boot.js"}:
            raise HTTPException(404)
        return FileResponse(STATIC / asset)

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon():
        return Response(status_code=204)

    @app.api_route("/{path:path}", methods=["GET", "POST"], include_in_schema=False)
    async def upstream(request: Request, path: str):
        if request.method == "GET":
            if not path and engine.state in {"verifying", "starting", "failed"}:
                return HTMLResponse(template("boot.html"))
            if not path or path in NATIVE_ASSETS or GET_NATIVE.fullmatch(path):
                return await relay(request, path)
        elif POST_NATIVE.fullmatch(path):
            if path == "api/sessions":
                if engine.state != "ready":
                    return JSONResponse({"error": "Engine is warming up"}, status_code=503)
                data = await request.body()
                try:
                    opts = json.loads(data)
                    if (
                        not isinstance(opts, dict)
                        or int(opts.get("concurrency", 1)) != 1
                        or not 1 <= int(opts.get("batch", 1)) <= 8
                    ):
                        raise ValueError
                except (ValueError, TypeError, OverflowError):
                    return JSONResponse(
                        {"error": "Use one worker with a batch of 1 to 8"}, status_code=422
                    )
                return await relay(request, path, body=data)
            return await relay(request, path)
        return JSONResponse({"error": "Route unavailable in the local deployment"}, status_code=404)

    return app
