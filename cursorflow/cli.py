"""CLI entry point for CursorFlow."""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .config import CursorFlowConfig
from .connectors import CONNECTORS, claude_code_command, mcp_snippet


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="cursorflow", description="Minimalist, safety-first AI desktop companion & MCP hub.")
    p.add_argument("--version", action="version", version=f"cursorflow {__version__}")
    sub = p.add_subparsers(dest="cmd")

    sub.add_parser("ui", help="launch the CursorFlow desktop app")
    sub.add_parser("capsule", help="launch the floating oval Mic/Stop watermark capsule")
    ag = sub.add_parser("agent", help="run the vision-action desktop agent loop")
    ag.add_argument("goal", help="goal to complete on screen")
    ag.add_argument("--mode", default="dry-run", choices=["dry-run", "guide", "live"])
    ag.add_argument("--max-steps", type=int, default=8)

    demo = sub.add_parser("demo-cursor", help="flow every CursorFlow pointer animation on screen")
    demo.add_argument("--style", default="apple-black", choices=["apple-black", "stealth-white", "crimson-edge"])

    sub.add_parser("mcp", help="run the CursorFlow MCP server over stdio")

    conn = sub.add_parser("connect", help="list all 20 AI connectors or print an MCP snippet")
    conn.add_argument("app_id", nargs="?", help="optional connector id (e.g. antigravity, claude-desktop, claude-code, cursor-ide)")

    sub.add_parser("scan", help="read-only scan for installed AI apps on this PC")

    ca = sub.add_parser("auto-connect", help="safely install CursorFlow MCP into an app (with .bak backup)")
    ca.add_argument("app_id", help="app id (e.g. antigravity, claude-desktop, cursor-ide, windsurf, zed)")

    sub.add_parser("doctor", help="check local readiness (env var names only, never prints values)")

    args = p.parse_args(argv)
    cmd = args.cmd or "ui"

    if cmd == "ui":
        from .ui import launch_app

        return launch_app()
    if cmd == "capsule":
        from .capsule import launch_capsule

        return launch_capsule()
    if cmd == "agent":
        from .agent import run_agent

        cfg = CursorFlowConfig.load()
        cfg.mode = args.mode
        res = run_agent(args.goal, cfg, max_steps=args.max_steps, log_cb=print)
        print(f"STATUS: {res.status} ({res.turns} turns, {res.duration_ms:.0f} ms) -- {res.summary}")
        return 0 if res.status == "done" else 1
    if cmd == "demo-cursor":
        from .cursor import run_demo

        return run_demo(style=args.style)
    if cmd == "mcp":
        from .mcp_server import run

        run()
        return 0
    if cmd == "connect":
        if args.app_id:
            if args.app_id == "claude-code":
                print(claude_code_command())
            else:
                print(mcp_snippet(args.app_id))
            return 0
        for c in CONNECTORS:
            free = " [free]" if c.free_tier else ""
            print(f"{c.id:16s}  {c.kind:10s}  {c.name}{free}")
        return 0
    if cmd == "scan":
        from .discovery import scan_ai_apps

        for det in scan_ai_apps():
            st = "CONNECTED" if det.connected else ("FOUND" if det.installed else "missing")
            print(f"{det.id:16s}  {st:10s}  {det.name} — {det.note}")
        return 0
    if cmd == "auto-connect":
        from .discovery import connect_app_mcp

        ok, msg = connect_app_mcp(args.app_id)
        print(msg)
        return 0 if ok else 1
    if cmd == "doctor":
        cfg = CursorFlowConfig.load()
        print(f"CursorFlow {__version__} | mode={cfg.mode} | provider={cfg.provider} | style={cfg.cursor_style}")
        for c in CONNECTORS:
            if c.env_key:
                state = "set" if cfg.has_api_key(c.id) else "missing"
                print(f"  {c.env_key:20s}  {state}")
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
