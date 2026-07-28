#!/usr/bin/env python3
"""Reject removed ORRO command invocations in active documentation."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PLAN_PATH = ROOT / "packaging/command-migration-plan.v0.json"
DOC_SUFFIXES = {".md", ".rst", ".txt"}
ALLOWED_PATH_PARTS = {".venv", "fixtures", "migration", "compatibility"}


def fail(message: str) -> None:
    print(f"ORRO removed-command documentation violation: {message}", file=sys.stderr)
    raise SystemExit(1)


def removed_commands() -> dict[str, str]:
    try:
        payload = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail(f"could not read command source {PLAN_PATH}: {exc}")
    commands = payload.get("removed_commands")
    if not isinstance(commands, dict) or not commands or not all(isinstance(k, str) and isinstance(v, str) for k, v in commands.items()):
        fail("command source must contain a non-empty removed_commands string map")
    return commands


def violation_pattern(commands: dict[str, str]) -> re.Pattern[str]:
    names = "|".join(re.escape(name) for name in commands)
    return re.compile(rf"\borro\s+(?:{names})(?=\s|`|$)", re.IGNORECASE)


def is_allowed(path: Path) -> bool:
    relative = path.relative_to(ROOT)
    return bool({part.lower() for part in relative.parts} & ALLOWED_PATH_PARTS)


def scan(pattern: re.Pattern[str]) -> list[str]:
    findings: list[str] = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in DOC_SUFFIXES or is_allowed(path):
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except UnicodeDecodeError:
            continue
        for line_number, line in enumerate(lines, 1):
            if pattern.search(line):
                findings.append(f"{path.relative_to(ROOT)}:{line_number}: {line.strip()}")
    return findings


def self_test() -> None:
    commands = removed_commands()
    assert commands["lock"] == "engine-lock"
    pattern = violation_pattern(commands)
    assert pattern.search("orro lock --json")
    assert pattern.search("orro next")
    assert pattern.search("orro report run")
    assert not pattern.search("orro status --latest")
    assert is_allowed(ROOT / "tests/fixtures/example.md")
    print("ORRO removed-command documentation self-test: pass")


def main() -> int:
    if "--self-test" in sys.argv[1:]:
        self_test()
        return 0
    findings = scan(violation_pattern(removed_commands()))
    if findings:
        fail("\n" + "\n".join(findings))
    print("ORRO removed-command documentation: pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
