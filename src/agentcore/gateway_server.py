from __future__ import annotations
import argparse
from agentcore.gateway import serve_gateway


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--path", default=".")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8787)
    p.add_argument("--control-port", type=int, default=8765)
    args = p.parse_args()
    serve_gateway(args.path, host=args.host, port=args.port, control_port=args.control_port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
