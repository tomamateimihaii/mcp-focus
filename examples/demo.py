"""Measure and exercise a three-tool profile for the official Git MCP server."""

import asyncio
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from mcp import Client, StdioServerParameters


def focus(*args: str) -> dict:
    response = subprocess.check_output(
        [sys.executable, "-m", "mcp_focus", *args], text=True, timeout=60,
    )
    return json.loads(response)


async def demo(root: Path) -> None:
    repo = root / "example checkout"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "first-draft.txt").write_text("a local edit\n", encoding="utf-8")
    upstream = [sys.executable, "-m", "mcp_server_git", "-r", str(repo)]
    profile = str(root / "review.focus.json")
    report = focus("plan", "--task", "status staged unstaged diff",
                   "--limit", "3", "--out", profile, "--", *upstream)
    print(f"{report['available']} tools -> {len(report['selected'])} tools")
    print(f"{report['full_bytes']:,} -> {report['focused_bytes']:,} catalog bytes "
          f"({report['reduction_percent']}% smaller)")
    if set(report["selected"]) != {"git_status", "git_diff_staged", "git_diff_unstaged"}:
        raise RuntimeError(f"Unexpected selection: {report['selected']}")
    if focus("check", profile, "--", *upstream) != report:
        raise RuntimeError("The live catalog changed after planning")

    wrapper = StdioServerParameters(
        command=sys.executable, args=["-m", "mcp_focus", "serve", profile, "--", *upstream],
    )
    async with Client(wrapper) as client:
        tools = await client.list_tools()
        names = [tool.name for tool in tools.tools]
        if names != report["selected"]:
            raise RuntimeError(f"Unexpected tools from the live server: {names}")
        print("Available:", ", ".join(names))
        result = await client.call_tool("git_status", {"repo_path": str(repo)})
        if result.is_error or "first-draft.txt" not in result.model_dump_json():
            raise RuntimeError("git_status did not report the example file")
        print("git_status found first-draft.txt")
        hidden = await client.call_tool("git_log", {"repo_path": str(repo)})
        if not hidden.is_error or "outside this profile" not in hidden.model_dump_json():
            raise RuntimeError("Unexpected response for the unselected git_log tool")
        print("git_log was rejected by the profile")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="mcp-focus-") as directory:
        asyncio.run(demo(Path(directory).resolve()))
