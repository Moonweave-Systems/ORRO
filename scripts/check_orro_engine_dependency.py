#!/usr/bin/env python3
"""Check that the package dependency floor tracks the pinned witnessd engine."""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
PYPROJECT_PATH = ROOT / "pyproject.toml"
ENGINE_LOCK_PATH = ROOT / "engine-lock" / "orro-e2e-engine-lock.json"
REQUIREMENT_RE = re.compile(r"^witnessd>=(\d+\.\d+\.\d+),<(\d+\.\d+\.\d+)$")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")


class DependencyError(RuntimeError):
    pass


def version_tuple(label: str, value: Any) -> tuple[int, int, int]:
    if not isinstance(value, str) or VERSION_RE.fullmatch(value) is None:
        raise DependencyError(f"{label} must be an X.Y.Z version")
    return tuple(int(part) for part in value.split("."))  # type: ignore[return-value]


def parse_requirement(text: str) -> tuple[str, str]:
    match = re.search(r"^dependencies\s*=\s*(\[[\s\S]*?\])", text, flags=re.MULTILINE)
    if match is None:
        raise DependencyError("pyproject.toml project dependencies are missing")
    try:
        dependencies = ast.literal_eval(match.group(1))
    except (SyntaxError, ValueError) as exc:
        raise DependencyError(f"could not parse pyproject.toml dependencies: {exc}") from exc
    if not isinstance(dependencies, list):
        raise DependencyError("pyproject.toml dependencies must be a list")
    witnessd = [item for item in dependencies if isinstance(item, str) and item.startswith("witnessd")]
    if len(witnessd) != 1:
        raise DependencyError("pyproject.toml must declare exactly one witnessd dependency")
    match = REQUIREMENT_RE.fullmatch(witnessd[0])
    if match is None:
        raise DependencyError("witnessd dependency must be witnessd>=X.Y.Z,<A.B.C")
    return match.group(1), match.group(2)


def validate(requirement_text: str, lock: dict[str, Any]) -> None:
    minimum_text, upper_text = parse_requirement(requirement_text)
    minimum = version_tuple("declared witnessd floor", minimum_text)
    upper = version_tuple("declared witnessd upper bound", upper_text)
    if upper <= minimum:
        raise DependencyError("declared witnessd upper bound must exceed its floor")
    witnessd = lock.get("witnessd")
    if not isinstance(witnessd, dict):
        raise DependencyError("engine lock witnessd entry must be an object")
    locked = version_tuple("locked witnessd version", witnessd.get("version"))
    if not minimum <= locked < upper:
        raise DependencyError("locked witnessd version must satisfy the declared dependency range")
    if minimum < locked:
        raise DependencyError("declared witnessd floor must be greater than or equal to the locked version")


def check_repository() -> None:
    try:
        requirement_text = PYPROJECT_PATH.read_text(encoding="utf-8")
        lock = json.loads(ENGINE_LOCK_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DependencyError(f"could not read dependency metadata: {exc}") from exc
    if not isinstance(lock, dict):
        raise DependencyError("engine lock must contain an object")
    validate(requirement_text, lock)


def self_test() -> int:
    requirement = '[project]\ndependencies = ["witnessd>=2.36.0,<3.0.0"]\n'
    lock = {"witnessd": {"version": "2.36.0"}}
    validate(requirement, lock)
    for label, forged_requirement, forged_lock in (
        ("lower floor", 'witnessd>=2.35.0,<3.0.0', lock),
        ("lock above upper bound", requirement, {"witnessd": {"version": "3.0.0"}}),
    ):
        try:
            validate(f'[project]\ndependencies = ["{forged_requirement}"]\n', forged_lock)
        except DependencyError:
            continue
        raise DependencyError(f"self-test accepted {label}")
    print("ORRO engine dependency self-test: pass")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    try:
        if args.self_test:
            return self_test()
        check_repository()
    except DependencyError as exc:
        print(f"ORRO engine dependency violation: {exc}", file=sys.stderr)
        return 1
    print("ORRO engine dependency: pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
