"""Container readiness probe."""

import json
import urllib.request


def main():
    local = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with local.open("http://127.0.0.1:23765/health", timeout=5) as res:
        return 0 if json.load(res)["ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
