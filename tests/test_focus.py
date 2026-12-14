import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from mcp import Client
from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool

from mcp_focus.bridge import discover, focused_server
from mcp_focus.cli import parameters, parse
from mcp_focus.catalog import (
    catalog_bytes, descriptor, fingerprint, metrics, read_profile, select, verified, write_profile,
)


def tool(name, description="", fields=()):
    return Tool(
        name=name, description=description,
        input_schema={"type": "object", "properties": {f: {"type": "string"} for f in fields}},
    )


STATUS = tool("getStatus", "Current état")
DIFF = tool("diff_files", "Review proposed edits", ("filename",))
LOG = tool("show_log", "View status history")
CATALOG = {item.name: item for item in (STATUS, DIFF, LOG)}


class PlanningTests(unittest.TestCase):
    def test_upstream_arguments_and_environment(self):
        args = parse(["--pass-env", "EXAMPLE", "inspect", "--", "server", "--", "argument"])
        with patch.dict(os.environ, {"EXAMPLE": "value", "OTHER": "unrelated"}, clear=True):
            server = parameters(args)
            self.assertEqual(server.args, ["--", "argument"])
            self.assertEqual(server.env, {"EXAMPLE": "value"})
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                parameters(args)

    def test_exact_utf8_budget_with_array_punctuation(self):
        items = [STATUS, DIFF]
        expected = len(b"[" + descriptor(STATUS) + b"," + descriptor(DIFF) + b"]")
        self.assertEqual(catalog_bytes(items), expected)
        self.assertEqual(select(CATALOG, "diff", [STATUS.name], [], 2, expected), items)
        self.assertEqual(select(CATALOG, "diff", [STATUS.name], [], 2, expected - 1), [STATUS])

    def test_ranking_uses_camel_case_and_schema_properties(self):
        self.assertEqual(select(CATALOG, "status", [], [], 1, 9999), [STATUS])
        self.assertEqual(select(CATALOG, "filename", [], [], 3, 9999), [DIFF])

    def test_no_query_means_only_explicit_names(self):
        self.assertEqual(select(CATALOG, "", [LOG.name], [], 5, 9999), [LOG])

    def test_exclusion_and_order(self):
        reversed_catalog = dict(reversed(list(CATALOG.items())))
        for source in (CATALOG, reversed_catalog):
            self.assertEqual(select(source, "status", [], [STATUS.name], 3, 9999), [LOG])

    def test_reject_invalid_requirements(self):
        for keep, exclude, limit, budget in (
            (["missing"], [], 3, 9999),
            ([STATUS.name], [STATUS.name], 3, 9999),
            ([STATUS.name], [], 1, 2),
            ([STATUS.name, DIFF.name], [], 1, 9999),
            ([], [], 2, 9999),
        ):
            with self.subTest(keep=keep, limit=limit, budget=budget):
                with self.assertRaises(ValueError):
                    select(CATALOG, "unrelated", keep, exclude, limit, budget)

    def test_profile_roundtrip_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.json"
            write_profile(path, [STATUS])
            with self.assertRaises(ValueError):
                write_profile(path, [DIFF])
            expected = read_profile(path)
            self.assertEqual(verified(CATALOG, expected), [STATUS])
            self.assertNotIn(STATUS.description, path.read_text(encoding="utf-8"))
            self.assertGreater(metrics(CATALOG, [STATUS])["reduction_percent"], 0)

    def test_reject_missing_or_modified_selected_tools(self):
        expected = {STATUS.name: fingerprint(STATUS)}
        for source in ({}, {STATUS.name: tool(STATUS.name, "changed")},
                       {STATUS.name: tool(STATUS.name, STATUS.description, ["new"])}):
            with self.assertRaises(ValueError):
                verified(source, expected)
        self.assertEqual(verified({**CATALOG, "extra": tool("extra")}, expected), [STATUS])

    def test_invalid_profiles(self):
        entry = {"name": STATUS.name, "sha256": fingerprint(STATUS)}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "profile.json"
            for entries in ([], [entry, entry], [{"name": "x", "sha256": "bad"}]):
                path.write_text(json.dumps({"version": 1, "tools": entries}), encoding="utf-8")
                with self.assertRaises(ValueError):
                    read_profile(path)


class Upstream:
    def __init__(self):
        self.calls = []
        self.pages = {
            None: ListToolsResult(tools=[STATUS], next_cursor="next"),
            "next": ListToolsResult(tools=[DIFF, LOG]),
        }

    async def list_tools(self, *, cursor):
        return self.pages[cursor]

    async def call_tool(self, name, arguments, **options):
        self.calls.append((name, arguments))
        return CallToolResult(
            content=[TextContent(type="text", text="upstream result")],
            structured_content={"value": 7}, is_error=name == DIFF.name,
        )


class ServerTests(unittest.IsolatedAsyncioTestCase):
    async def test_pagination(self):
        self.assertEqual(await discover(Upstream()), CATALOG)

    async def test_reject_duplicates_and_cycles(self):
        for page in (ListToolsResult(tools=[STATUS]), ListToolsResult(tools=[], next_cursor="next")):
            source = Upstream()
            source.pages["next"] = page
            with self.assertRaises(ValueError):
                await discover(source)

    async def test_visible_names_and_forwarding(self):
        upstream = Upstream()
        async with Client(focused_server(upstream, [DIFF, STATUS])) as client:
            response = await client.list_tools()
            self.assertEqual(response.tools, [DIFF, STATUS])
            success = await client.call_tool(STATUS.name, {})
            self.assertEqual(success.structured_content, {"value": 7})
            self.assertFalse(success.is_error)
            failure = await client.call_tool(DIFF.name, {"filename": "file.txt"})
            self.assertTrue(failure.is_error)
            self.assertEqual(failure.content[0].text, "upstream result")
            hidden = await client.call_tool(LOG.name, {})
            self.assertTrue(hidden.is_error)
            self.assertEqual(upstream.calls, [(STATUS.name, {}), (DIFF.name, {"filename": "file.txt"})])
