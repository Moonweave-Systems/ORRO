"""Thin ORRO product command.

ORRO owns the user-facing command and delegates execution to the pinned
witnessd-hosted ORRO surface. It does not implement engine logic locally.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.metadata
import json
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

from . import VersionMetadataError, get_version


SCHEMA_VERSION = "0.1"
DEFAULT_ENGINE_COMMAND = f"{sys.executable} -m orro"
PUBLIC_MODE_ROW = re.compile(
    r"^\|\s*`orro(?:\s+([^`\s]+)[^`]*)?`\s*\|",
    re.MULTILINE,
)


class WrapperError(RuntimeError):
    def __init__(
        self, code: str, message: str, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


def boundary() -> dict[str, Any]:
    return {
        "contains_engine_logic": False,
        "implements_proofrun": False,
        "implements_proofcheck": False,
        "delegates_to_witnessd_hosted_orro": True,
        "owns_orro_command": True,
        "executes_proofrun_itself": False,
        "verifies_evidence_itself": False,
        "approves_merge": False,
        "raises_assurance": False,
        "depone_verifies": True,
        "witnessd_executes": True,
        "orro_exposes_workflow": True,
    }


def wrapper_info() -> dict[str, Any]:
    return {
        "kind": "orro-wrapper-info",
        "schema_version": SCHEMA_VERSION,
        "version": get_version(),
        "current_command_source": "ORRO-owned orro console script",
        "published_package": True,
        "published_package_scope": "product-line",
        "not_proof": True,
        "not_verifier_truth": True,
        "boundary": boundary(),
    }


def error_payload(exc: WrapperError) -> dict[str, Any]:
    return {
        "kind": "orro-wrapper-error",
        "schema_version": SCHEMA_VERSION,
        "error": {
            "code": exc.code,
            "message": exc.message,
            "details": exc.details,
        },
        "boundary": boundary(),
    }


def resolve_engine_command(raw: str | None) -> list[str]:
    command = raw or os.environ.get("ORRO_ENGINE_COMMAND") or DEFAULT_ENGINE_COMMAND
    try:
        parts = shlex.split(command)
    except ValueError as exc:
        raise WrapperError(
            "ERR_ORRO_WRAPPER_ENGINE_COMMAND_INVALID",
            "engine command could not be parsed",
            {"command": command},
        ) from exc
    if not parts:
        raise WrapperError(
            "ERR_ORRO_WRAPPER_ENGINE_COMMAND_INVALID",
            "engine command must not be empty",
        )
    return parts


def delegate(engine_command: str | None, delegate_args: list[str]) -> int:
    if delegate_args and delegate_args[0] == "--":
        delegate_args = delegate_args[1:]
    if not delegate_args:
        raise WrapperError(
            "ERR_ORRO_WRAPPER_DELEGATE_ARGS_REQUIRED",
            "delegate requires engine command arguments after --",
        )
    command = [*resolve_engine_command(engine_command), *delegate_args]
    child_env = os.environ.copy()
    child_env["ORRO_WRAPPER_DELEGATION"] = "1"
    completed = subprocess.run(command, check=False, env=child_env)
    return completed.returncode


def engine_public_command_map() -> dict[str, str]:
    try:
        engine_module = importlib.import_module("orro.__main__")
    except (ImportError, OSError) as exc:
        raise WrapperError(
            "ERR_ORRO_WRAPPER_ENGINE_SURFACE_UNAVAILABLE",
            "the pinned witnessd engine command map is unavailable",
            {"detail": str(exc)},
        ) from exc
    command_map = getattr(engine_module, "ORRO_COMMAND_MAP", None)
    if not isinstance(command_map, dict) or not command_map:
        raise WrapperError(
            "ERR_ORRO_WRAPPER_ENGINE_SURFACE_UNAVAILABLE",
            "the pinned witnessd engine did not expose ORRO_COMMAND_MAP",
        )
    if not all(
        isinstance(public, str)
        and public
        and isinstance(target, str)
        and target
        for public, target in command_map.items()
    ):
        raise WrapperError(
            "ERR_ORRO_WRAPPER_ENGINE_SURFACE_INVALID",
            "the pinned witnessd ORRO_COMMAND_MAP must map non-empty strings",
        )
    return cast(dict[str, str], command_map)


def packaged_skill_documents() -> dict[str, str]:
    try:
        distribution = importlib.metadata.distribution("witnessd")
    except importlib.metadata.PackageNotFoundError as exc:
        raise WrapperError(
            "ERR_ORRO_WRAPPER_SKILL_SURFACE_UNAVAILABLE",
            "the pinned witnessd packaged skill documents are unavailable",
            {"distribution": "witnessd"},
        ) from exc

    candidate_paths: list[Path] = []
    for entry in distribution.files or ():
        relative = Path(str(entry))
        if (
            relative.name.startswith("SKILL")
            and relative.suffix == ".md"
            and "share/witnessd" in relative.as_posix()
        ):
            candidate_paths.append(Path(distribution.locate_file(entry)))
    for prefix in dict.fromkeys((sys.prefix, sys.base_prefix)):
        candidate_paths.extend(
            sorted((Path(prefix) / "share" / "witnessd").glob("SKILL*.md"))
        )
    try:
        engine_module = importlib.import_module("orro.__main__")
        source_root = Path(engine_module.__file__).resolve().parents[1]
        candidate_paths.extend(sorted(source_root.glob("SKILL*.md")))
    except (AttributeError, ImportError, OSError, TypeError):
        pass

    documents: dict[str, str] = {}
    for path in dict.fromkeys(candidate_paths):
        if not path.is_file() or path.name in documents:
            continue
        try:
            documents[path.name] = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise WrapperError(
                "ERR_ORRO_WRAPPER_SKILL_SURFACE_UNAVAILABLE",
                "a pinned witnessd packaged skill document could not be read",
                {"path": str(path), "detail": str(exc)},
            ) from exc
    if not documents:
        raise WrapperError(
            "ERR_ORRO_WRAPPER_SKILL_SURFACE_UNAVAILABLE",
            "the pinned witnessd distribution contains no packaged skill documents",
            {"distribution": "witnessd"},
        )
    return documents


def documented_public_commands(skill_documents: Mapping[str, str]) -> set[str]:
    commands: set[str] = set()
    for text in skill_documents.values():
        commands.update(
            command
            for command in PUBLIC_MODE_ROW.findall(text)
            if command
        )
    return commands


def check_surface_parity(
    *,
    command_map: Mapping[str, str] | None = None,
    skill_documents: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    resolved_map = (
        dict(command_map) if command_map is not None else engine_public_command_map()
    )
    resolved_documents = (
        dict(skill_documents)
        if skill_documents is not None
        else packaged_skill_documents()
    )
    documented_commands = documented_public_commands(resolved_documents)
    missing_commands = sorted(documented_commands - set(resolved_map))
    if missing_commands:
        raise WrapperError(
            "ERR_ORRO_WRAPPER_SURFACE_PARITY",
            "packaged skill documents name commands missing from the pinned engine map",
            {
                "missing_commands": missing_commands,
                "skill_documents": sorted(resolved_documents),
            },
        )
    return {
        "documented_commands": sorted(documented_commands),
        "engine_commands": sorted(resolved_map),
        "skill_documents": sorted(resolved_documents),
    }


def self_test() -> int:
    info = wrapper_info()
    assert info["kind"] == "orro-wrapper-info"
    assert info["boundary"]["contains_engine_logic"] is False
    assert info["boundary"]["implements_proofrun"] is False
    assert info["boundary"]["implements_proofcheck"] is False
    assert resolve_engine_command("python3 -m orro") == [
        "python3",
        "-m",
        "orro",
    ]
    try:
        delegate("python3 -m orro", [])
    except WrapperError as exc:
        assert exc.code == "ERR_ORRO_WRAPPER_DELEGATE_ARGS_REQUIRED"
    else:
        raise AssertionError("empty delegate args did not fail")
    try:
        parity = check_surface_parity()
    except WrapperError as exc:
        if exc.code not in {
            "ERR_ORRO_WRAPPER_ENGINE_SURFACE_UNAVAILABLE",
            "ERR_ORRO_WRAPPER_SKILL_SURFACE_UNAVAILABLE",
        }:
            raise
        parity = {
            "decision": "not-checked",
            "reason": exc.code,
            "detail": exc.message,
        }
    print(
        json.dumps(
            {
                "kind": "orro-wrapper-self-test-result",
                "schema_version": SCHEMA_VERSION,
                "decision": "pass",
                "surface_parity": parity,
                "boundary": boundary(),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


def parse_args(
    argv: list[str],
    *,
    command_map: Mapping[str, str] | None = None,
) -> argparse.Namespace:
    delegated_commands = dict(command_map or {})
    parser = argparse.ArgumentParser(
        description=(
            "ORRO product command.\n\n"
            "All workflow commands shown in usage are delegated to the pinned "
            "witnessd engine; the wrapper does not implement engine logic."
        ),
        epilog="""Run a workflow command directly:
  orro <command> [args]

Run it through the explicit delegation form:
  orro delegate -- <command> [args]

Show the authoritative engine command list:
  orro delegate -- --help""",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--engine-command",
        help="Pinned witnessd ORRO command to delegate to. Defaults to current Python -m orro.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit JSON for wrapper-owned commands. JSON is the default for boundary/self-test.",
    )
    parser.add_argument(
        "--version", action="store_true", help="Print wrapper version and exit."
    )
    subparsers = parser.add_subparsers(dest="command")

    subparsers.add_parser("boundary", help="Print wrapper boundary metadata.")
    subparsers.add_parser(
        "self-test",
        help="Check wrapper boundaries and packaged skill/engine command parity.",
    )
    delegate_parser = subparsers.add_parser(
        "delegate", help="Delegate explicitly to the witnessd-hosted ORRO command."
    )
    delegate_parser.add_argument("delegate_args", nargs=argparse.REMAINDER)
    for command in delegated_commands:
        if command not in {"boundary", "self-test", "delegate"}:
            subparsers.add_parser(command, add_help=False)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    raw_args = sys.argv[1:] if argv is None else argv
    local_commands = {"boundary", "self-test", "delegate"}
    if (
        raw_args
        and raw_args[0] not in local_commands
        and not raw_args[0].startswith("-")
    ):
        return delegate(None, raw_args)
    try:
        help_requested = raw_args == ["-h"] or raw_args == ["--help"]
        args = parse_args(
            raw_args,
            command_map=engine_public_command_map() if help_requested else None,
        )
        if args.version:
            print(get_version())
            return 0
        if args.command in (None, "boundary"):
            print(json.dumps(wrapper_info(), indent=2, sort_keys=True))
            return 0
        if args.command == "self-test":
            return self_test()
        if args.command == "delegate":
            return delegate(args.engine_command, args.delegate_args)
        raise WrapperError(
            "ERR_ORRO_WRAPPER_COMMAND_UNKNOWN",
            "unknown wrapper command",
            {"command": args.command},
        )
    except WrapperError as exc:
        print(json.dumps(error_payload(exc), indent=2, sort_keys=True), file=sys.stderr)
        return 2
    except VersionMetadataError as exc:
        error = WrapperError(
            "ERR_ORRO_WRAPPER_METADATA_MISSING",
            "package metadata for ORRO wrapper is not installed",
            {"distribution": exc.distribution},
        )
        print(
            json.dumps(error_payload(error), indent=2, sort_keys=True), file=sys.stderr
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
