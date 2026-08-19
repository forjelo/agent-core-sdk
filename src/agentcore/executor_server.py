from __future__ import annotations

import argparse
from agentcore.executor import serve_executor


def main() -> int:
    parser = argparse.ArgumentParser(description="AgentCore stateless execution worker")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8790)
    args = parser.parse_args()
    serve_executor(host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
