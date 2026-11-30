"""Command-line entry point: ``unified-ai``."""

from __future__ import annotations

import argparse
import json
import logging
import pathlib
import sys
from collections.abc import Sequence
from dataclasses import asdict

from unified_ai import __version__
from unified_ai.config import PlatformConfig
from unified_ai.errors import UnifiedAIError
from unified_ai.keys import hash_key
from unified_ai.logging_config import configure_logging
from unified_ai.types import ChatRequest


def _load(path: pathlib.Path) -> PlatformConfig:
    if not path.is_file():
        raise UnifiedAIError(f"config file {path} not found")
    return PlatformConfig.load(path)


def _chat(args: argparse.Namespace) -> int:
    router = _load(args.config).build_router()
    routed = router.complete(ChatRequest.from_prompt(args.route, args.prompt, args.system))
    print(
        json.dumps(
            {
                "content": routed.response.content,
                "provider": routed.response.provider,
                "model": routed.response.model,
                "usage": routed.response.usage.model_dump(),
                "attempts": [asdict(a) for a in routed.attempts],
            },
            indent=2,
        )
    )
    return 0


def _routes(args: argparse.Namespace) -> int:
    cfg = _load(args.config)
    print(
        json.dumps(
            {r: [t.model_dump(exclude_none=True) for t in ts] for r, ts in cfg.routes.items()},
            indent=2,
        )
    )
    return 0


def _serve(args: argparse.Namespace) -> int:
    try:
        import uvicorn  # noqa: PLC0415 - optional 'gateway' extra, imported on demand

        from unified_ai.gateway import create_app  # noqa: PLC0415
    except ImportError as exc:
        raise UnifiedAIError(
            "the gateway needs the 'gateway' extra: uv sync --extra gateway"
        ) from exc
    cfg = _load(args.config)
    configure_logging("INFO", sys.stderr)
    app = create_app(cfg.build_router(), cfg.gateway)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")  # pragma: no cover
    return 0  # pragma: no cover


def _hash_key(_: argparse.Namespace) -> int:
    raw = sys.stdin.readline().strip()
    if not raw:
        raise UnifiedAIError("provide the API key on stdin")
    print(hash_key(raw))
    return 0


def _serve(args: argparse.Namespace) -> int:
    try:
        import uvicorn  # noqa: PLC0415 - optional 'gateway' extra, imported on demand

        from unified_ai.gateway import create_app  # noqa: PLC0415
    except ImportError as exc:
        raise UnifiedAIError(
            "the gateway needs the 'gateway' extra: uv sync --extra gateway"
        ) from exc
    cfg = _load(args.config)
    configure_logging("INFO", sys.stderr)
    app = create_app(cfg.build_router(), cfg.gateway)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")  # pragma: no cover
    return 0  # pragma: no cover


def _hash_key(_: argparse.Namespace) -> int:
    raw = sys.stdin.readline().strip()
    if not raw:
        raise UnifiedAIError("provide the API key on stdin")
    print(hash_key(raw))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="unified-ai", description="Unified model access")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--config", type=pathlib.Path, default=pathlib.Path("platform.toml"))
    sub = parser.add_subparsers(dest="command", required=True)
    chat = sub.add_parser("chat", help="send one prompt through a route")
    chat.add_argument("prompt")
    chat.add_argument("--route", default="default")
    chat.add_argument("--system")
    chat.set_defaults(func=_chat)
    routes = sub.add_parser("routes", help="print configured routes")
    routes.set_defaults(func=_routes)
    serve = sub.add_parser("serve", help="run the OpenAI-compatible HTTP gateway")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8080)
    serve.set_defaults(func=_serve)
    hk = sub.add_parser("hash-key", help="read an API key on stdin, print its config hash")
    hk.set_defaults(func=_hash_key)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.ERROR, stream=sys.stderr)
    try:
        code: int = args.func(args)
    except UnifiedAIError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
