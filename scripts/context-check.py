#!/usr/bin/env python3
"""Read-only working-context budget and archive checks. Never print source text."""
import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def inspect(root):
    manifest = json.loads((root / ".dual-agent-kit.json").read_text(encoding="utf-8"))
    handoff = manifest["handoff"]
    shared = manifest["mode"] == "shared-docs"
    issues = []
    sizes = {}

    def read(name, limit=None):
        path = root / name
        if not path.resolve().is_relative_to(root) or not path.is_file():
            issues.append(f"missing or external: {name}")
            return ""
        size = path.stat().st_size
        sizes[name] = size
        if limit and size > limit:
            action = "archive completed items" if name == handoff else "extract reusable detail"
            issues.append(f"{name}: {size} > {limit} bytes, {action}")
        return path.read_text(encoding="utf-8")

    for name in ("AGENTS.md", "CLAUDE.md"):
        if shared or (root / name).exists():
            read(name, 2000)
    current = read(handoff, 6000)
    if shared:
        read("docs/agent/PITFALLS.md", 4000)
        history = root / "docs/agent/HISTORY"
        index = read("docs/agent/HISTORY/README.md")
        if not history.resolve().is_relative_to(root):
            return sizes, issues
        if (root / handoff).resolve().is_relative_to(history.resolve()):
            issues.append("active handoff inside HISTORY")
        links = set(re.findall(r'\]\((?:\./)?([^()/]+\.md)\)', index))
        for name in sorted(links):
            path = history / name
            if not path.is_file() or not path.resolve().is_relative_to(history.resolve()):
                issues.append(f"broken archive link: {name}")
        for path in sorted(history.glob("*.md")):
            if path.name != "README.md" and path.name not in links:
                issues.append(f"unindexed archive: {path.name}")
        for link in re.findall(r'\]\(([^)\s]*HISTORY/[^)#\s]+)', current):
            path = (root / handoff).parent / link
            if not path.is_file() or not path.resolve().is_relative_to(history.resolve()):
                issues.append("broken history link in handoff")
    return sizes, issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    sizes, issues = inspect(ROOT)
    if args.json:
        print(json.dumps({"bytes": sizes, "issues": issues}, ensure_ascii=False))
    else:
        for issue in issues:
            print("[context] WARN", issue)
        print("[context]", len(issues), "warnings")
    return int(args.strict and bool(issues))


if __name__ == "__main__":
    raise SystemExit(main())
