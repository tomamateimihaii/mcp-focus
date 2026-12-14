"""Deterministic tool selection and portable profile verification."""

import hashlib
import json
from pathlib import Path
import re

from mcp.types import Tool


def descriptor(tool: Tool) -> bytes:
    payload = tool.model_dump(mode="json", by_alias=True, exclude_none=True)
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def fingerprint(tool: Tool) -> str:
    return hashlib.sha256(descriptor(tool)).hexdigest()


def catalog_bytes(tools: list[Tool]) -> int:
    # Compact UTF-8 JSON array, including delimiters and commas.
    return 2 + sum(len(descriptor(tool)) for tool in tools) + max(0, len(tools) - 1)


def words(text: str) -> set[str]:
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    return set(re.findall(r"[^\W_]+", spaced.casefold()))


def relevance(tool: Tool, query: set[str]) -> int:
    names = words(tool.name)
    fields = tool.input_schema.get("properties") or {}
    arguments = words(" ".join(fields)) if isinstance(fields, dict) else set()
    description = words(tool.description or "") | words(tool.title or "")
    return sum(8 if term in names else 3 if term in arguments else 1
               for term in query & (names | arguments | description))


def select(catalog: dict[str, Tool], task: str, keep: list[str], exclude: list[str],
           limit: int, budget: int) -> list[Tool]:
    required = set(keep)
    blocked = set(exclude)
    unknown = (required | blocked) - catalog.keys()
    if unknown:
        raise ValueError(f"Unknown tool names: {', '.join(sorted(unknown))}")
    if required & blocked:
        raise ValueError("A required tool is also excluded")
    if len(required) > limit:
        raise ValueError("Required tools exceed --limit")
    chosen = [catalog[name] for name in sorted(required)]
    used = catalog_bytes(chosen)
    if used > budget:
        raise ValueError(f"Required tools need {used} bytes, above the {budget}-byte budget")
    query = words(task)
    ranked = []
    for name, tool in catalog.items():
        if name in required or name in blocked:
            continue
        score = relevance(tool, query)
        if score:
            ranked.append((-score, len(descriptor(tool)), name))
    for _, size, name in sorted(ranked):
        if len(chosen) == limit:
            break
        cost = size + bool(chosen)
        if used + cost <= budget:
            chosen.append(catalog[name])
            used += cost
    if not chosen:
        raise ValueError("No matching tools fit. Inspect the catalog or use --keep NAME.")
    return chosen


def write_profile(path: Path, tools: list[Tool]) -> None:
    entries = [{"name": tool.name, "sha256": fingerprint(tool)} for tool in tools]
    data = json.dumps({"version": 1, "tools": entries}, indent=2) + "\n"
    try:
        with path.open("x", encoding="utf-8") as file:
            file.write(data)
    except FileExistsError:
        raise ValueError(f"Profile already exists at {path}. Choose a new output path.") from None


def read_profile(path: Path) -> dict[str, str]:
    document = json.loads(path.read_text(encoding="utf-8-sig"))
    if (not isinstance(document, dict) or set(document) != {"version", "tools"}
            or type(document["version"]) is not int or document["version"] != 1
            or not isinstance(document["tools"], list) or not document["tools"]):
        raise ValueError("Expected a version 1 profile with a nonempty tools list")
    expected = {}
    for entry in document["tools"]:
        if (not isinstance(entry, dict) or set(entry) != {"name", "sha256"}
                or not isinstance(entry["name"], str) or not entry["name"].strip()
                or not isinstance(entry["sha256"], str)
                or not re.fullmatch("[0-9a-f]{64}", entry["sha256"])):
            raise ValueError("Invalid tool entry in profile")
        if entry["name"] in expected:
            raise ValueError(f"Duplicate profile tool {entry['name']!r}")
        expected[entry["name"]] = entry["sha256"]
    return expected


def verified(catalog: dict[str, Tool], expected: dict[str, str]) -> list[Tool]:
    missing = sorted(expected.keys() - catalog.keys())
    changed = sorted(name for name, digest in expected.items()
                     if name in catalog and fingerprint(catalog[name]) != digest)
    if missing or changed:
        raise ValueError(f"Review the upstream catalog and replan. Missing: {missing}. Changed: {changed}.")
    return [catalog[name] for name in expected]


def metrics(catalog: dict[str, Tool], chosen: list[Tool]) -> dict:
    full = catalog_bytes(list(catalog.values()))
    focused = catalog_bytes(chosen)
    return {
        "available": len(catalog), "selected": [tool.name for tool in chosen],
        "full_bytes": full, "focused_bytes": focused,
        "reduction_percent": round(100 * (full - focused) / full, 1),
    }
