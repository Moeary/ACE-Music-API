"""Run the ACE Music web editor and FastAPI gateway on one workstation."""

from __future__ import annotations

import argparse
import os
import secrets
from pathlib import Path

from . import __version__
from .weights import CREDIT, LICENSE, default_root


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, epilog=f"{CREDIT} · {LICENSE}")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__} · {CREDIT}")
    p.add_argument(
        "--backend", choices=("auto", "cuda", "ascend"), default=os.getenv("ACE_BACKEND", "auto")
    )
    p.add_argument(
        "--acceleration",
        choices=("standard", "graph", "fast"),
        default=os.getenv("ACE_ACCELERATION", "graph"),
    )
    p.add_argument("--weights", type=Path, default=default_root())
    p.add_argument("--data", type=Path, default=Path(os.getenv("ACE_DATA", "data")))
    p.add_argument("--port", type=int, default=int(os.getenv("ACE_PORT", "23765")))
    p.add_argument(
        "--host",
        choices=("127.0.0.1", "0.0.0.0"),
        default="127.0.0.1",
        help="Use 0.0.0.0 only in an isolated container with a loopback port mapping",
    )
    p.add_argument("--token-file", type=Path, default=os.getenv("ACE_API_TOKEN_FILE"))
    p.add_argument(
        "--init-token", action="store_true", help="Generate a key without starting the service"
    )
    p.add_argument(
        "--accept-license",
        action="store_true",
        help=f"Accept the model agreement, including Exhibit A: {LICENSE}",
    )
    args = p.parse_args()
    if not 1 <= args.port <= 65535:
        p.error("Invalid port")
    path = args.token_file or args.data / "api.token"
    if args.init_token:
        path.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            p.error(f"Key already exists at {path}")
        with os.fdopen(fd, "w") as dest:
            dest.write(secrets.token_urlsafe(32) + "\n")
        p.exit(message=f"Private token created at {path}\n")
    if not args.accept_license and os.getenv("ACE_ACCEPT_LICENSE") != "1":
        p.error("Review the agreement and pass --accept-license only if you agree")
    token = None if args.token_file else os.getenv("ACE_API_TOKEN")
    if not token:
        if not path.is_file():
            p.error(f"No key at {path}. Run with --init-token first")
        token = path.read_text(encoding="ascii").strip()
    if (
        len(token) < 32
        or len(token) > 256
        or not token.isascii()
        or not token.isprintable()
        or " " in token
    ):
        p.error("Use a private high-entropy token of 32–256 visible ASCII characters without spaces")
    return args, token


def main():
    args, token = parse_args()
    import uvicorn

    from .engine import Engine, Settings
    from .gateway import create_app

    settings = Settings.create(args.backend, args.acceleration, args.weights, args.data)
    app = create_app(Engine(settings), token)
    print(f"{CREDIT} · {settings.backend} · {settings.acceleration} · local service", flush=True)
    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        proxy_headers=False,
        server_header=False,
        workers=1,
        access_log=False,
        timeout_graceful_shutdown=15,
    )


if __name__ == "__main__":
    main()
