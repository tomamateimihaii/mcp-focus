# MCP Focus

Give a coding agent just the MCP tools needed for a task. MCP Focus reads a local stdio server's catalog, selects tools within a byte budget and exposes the selected tools under their original names and schemas. Save a profile once and reuse it across sessions.

In the included live Git demo, a working-tree review uses **3 of 14 tools**. The descriptor array shrinks from **9,694 to 1,545 UTF-8 bytes**, an 84.1% reduction. The agent can check status and inspect staged and unstaged diffs. The demo also verifies that a direct call to an unselected tool is rejected.

This addresses a [reported tool context problem in Codex](https://github.com/openai/codex/issues/9266). The measurement covers compact JSON tool descriptions and schemas. Actual token savings depend on how the client handles tool discovery. The wrapper still starts the upstream server and reads its catalog.

## Try it

Use Python 3.11+ and Git in a fresh virtual environment. The demo creates a temporary repository and talks to the [official Git MCP server](https://github.com/modelcontextprotocol/servers/tree/main/src/git) over stdio.

```sh
git clone https://github.com/tomamateimihaii/mcp-focus.git
cd mcp-focus
python -m pip install ".[demo]"
python examples/demo.py
```

For an existing MCP server, install just the wrapper with `python -m pip install git+https://github.com/tomamateimihaii/mcp-focus.git`.

## Build a review profile

From a Git checkout, use the same server command after `--` in each step. The example uses the demo dependency.

```sh
mcp-focus inspect -- python -m mcp_server_git -r .
mcp-focus plan --task "status staged unstaged diff" --limit 3 --budget 2048 --out review.focus.json -- python -m mcp_server_git -r .
mcp-focus check review.focus.json -- python -m mcp_server_git -r .
```

Review the selected names. Omitting `--out` gives a dry run. The ranker matches keywords against tool names, argument names and descriptions, in that order of weight. It uses smaller descriptors to break score ties and skips candidates that exceed the remaining budget. The default limits are five tools and 8,192 bytes.

Use repeated `--keep NAME` options for required tools and `--exclude NAME` to omit tools. For an exact selection, leave out `--task`.

```sh
mcp-focus plan --keep git_status --keep git_diff_staged --out staged.focus.json -- python -m mcp_server_git -r .
```

## Connect an agent

Use this as the client's stdio server command for the task. Replace the server's original entry for that session to avoid loading both catalogs.

```sh
mcp-focus serve review.focus.json -- python -m mcp_server_git -r .
```

For clients with an `mcpServers` configuration, replace the example paths with absolute paths on your machine.

```json
{
  "mcpServers": {
    "git-review": {
      "command": "/path/to/venv/bin/mcp-focus",
      "args": ["serve", "/path/to/review.focus.json", "--", "/path/to/venv/bin/python", "-m", "mcp_server_git", "-r", "/path/to/checkout"]
    }
  }
}
```

The upstream process inherits the MCP SDK's default environment. If it needs an additional variable, put `--pass-env NAME` before the subcommand. Use the same options for planning, checking and serving. Profiles store tool names and descriptor SHA-256 digests. The upstream command and environment stay in your client configuration.

## What happens when tools change?

Both `check` and `serve` validate the selected descriptors at startup. A missing tool or a change to its description, annotations or schema stops startup. Inspect the changes and write a fresh profile to a new path. Newly added tools stay outside the selection. Restart the wrapper to refresh a running session.

The wrapper handles synchronous MCP tool calls over stdio. It forwards arguments, structured results, content and tool errors. Resources, prompts, progress notifications and background tasks are outside its scope. Use trusted upstream commands and retain the client's usual approval controls. Profile matching compares descriptors and cannot verify the behavior of a tool implementation.

## Development

Run `python -m unittest discover -s tests -v` after installing the package. CI also exercises the Git demo with `mcp-server-git==2026.12.11`.

[MIT license](LICENSE)
