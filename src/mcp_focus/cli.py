"""Inspect, select and serve a task-specific set of MCP tools."""

import argparse
import asyncio
import json
import os
from pathlib import Path
import sys

from mcp import Client, StdioServerParameters

from .bridge import discover, serve
from .catalog import descriptor, metrics, read_profile, select, verified, write_profile


def parse(argv: list[str]):
    parser = argparse.ArgumentParser(
        prog="mcp-focus", description=__doc__,
        epilog="Append -- COMMAND [ARG ...] to launch the upstream stdio server.",
    )
    parser.add_argument("--pass-env", action="append", default=[], metavar="NAME",
                        help="also pass this environment variable to the server (repeatable)")
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("inspect", help="list available tools with descriptor byte sizes")
    plan = actions.add_parser("plan", help="select tools and optionally write a new profile")
    plan.add_argument("--task", default="", help="keywords for ranking candidate tools")
    plan.add_argument("--keep", action="append", default=[], help="required name (repeatable)")
    plan.add_argument("--exclude", action="append", default=[], help="omit a name (repeatable)")
    plan.add_argument("--limit", type=int, default=5, help="maximum selected tools")
    plan.add_argument("--budget", type=int, default=8192, help="maximum catalog bytes")
    plan.add_argument("--out", type=Path, help="write a new JSON profile")
    for action in ("check", "serve"):
        sub = actions.add_parser(action, help=f"{action} a saved profile")
        sub.add_argument("profile", type=Path)
    split = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:split])
    args.command = argv[split + 1:]
    if not args.command:
        parser.error("Supply the upstream server after --")
    if args.action == "plan":
        if not (args.task.strip() or args.keep):
            parser.error("Use --task or at least one --keep")
        if args.limit < 1 or args.budget < 2:
            parser.error("Specify at least one tool and two bytes")
    return args


def parameters(args) -> StdioServerParameters:
    environment = {}
    for key in args.pass_env:
        if key not in os.environ:
            raise ValueError(f"Missing environment variable {key!r}")
        environment[key] = os.environ[key]
    return StdioServerParameters(command=args.command[0], args=args.command[1:], env=environment)


async def run(args) -> None:
    expected = read_profile(args.profile) if args.action in ("serve", "check") else None
    upstream = parameters(args)
    async with Client(upstream) as client:
        catalog = await discover(client)
        if args.action == "inspect":
            report = [{"name": tool.name, "bytes": len(descriptor(tool)),
                       "description": tool.description} for tool in catalog.values()]
        else:
            if expected is not None:
                chosen = verified(catalog, expected)
            else:
                chosen = select(catalog, args.task, args.keep, args.exclude, args.limit, args.budget)
                if args.out:
                    write_profile(args.out, chosen)
            if args.action == "serve":
                await serve(client, chosen)
                return
            report = metrics(catalog, chosen)
    print(json.dumps(report, indent=2))


def reasons(error: Exception):
    if isinstance(error, ExceptionGroup):
        for cause in error.exceptions:
            yield from reasons(cause)
    else:
        yield str(error) or type(error).__name__


def main(argv=None) -> int:
    args = parse(sys.argv[1:] if argv is None else argv)
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        return 130
    except Exception as error:
        print("mcp-focus: " + " / ".join(reasons(error)), file=sys.stderr)
        return 2
    return 0
