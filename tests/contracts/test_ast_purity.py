"""AST-Pure Leaf Law and Zero-JVM verification tests for src/contracts/."""

from __future__ import annotations

import ast
import sys
import tomllib
from pathlib import Path

ALLOWED_THIRD_PARTY = frozenset({"pydantic"})
FORBIDDEN_MODULES = frozenset(
    {
        "ag_ui",
        "pydantic_settings",
        "fastapi",
        "langgraph",
        "fastmcp",
        "mlflow",
        "opentelemetry",
        "pyspark",
        "delta",
        "py4j",
        "uvicorn",
        "typer",
        "httpx",
        "jsonpatch",
    }
)
FORBIDDEN_JVM_DEPS = ("pyspark", "delta-spark", "py4j", "openjdk")


def _extract_imported_roots(py_file: Path) -> list[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                # Relative intra-package import within src/contracts/ is allowed.
                continue
            if node.module:
                imported.append(node.module)
    return imported


def test_contracts_ast_pure_leaf_law(repo_root: Path) -> None:
    contracts_dir = repo_root / "src" / "contracts"
    py_files = sorted(contracts_dir.rglob("*.py"))
    assert py_files, "Expected Python modules under src/contracts/"

    stdlib_names = set(sys.stdlib_module_names) | {"__future__"}
    violations: list[str] = []

    for py_file in py_files:
        for mod in _extract_imported_roots(py_file):
            top = mod.split(".", maxsplit=1)[0]
            if mod == "src.contracts" or mod.startswith("src.contracts."):
                continue
            if top in stdlib_names or top in ALLOWED_THIRD_PARTY:
                continue
            violations.append(
                f"{py_file.relative_to(repo_root).as_posix()}: forbidden import {mod!r}"
            )

    assert not violations, "AST-Pure Leaf Law violations:\n" + "\n".join(violations)


def test_contracts_explicitly_exclude_forbidden_frameworks(repo_root: Path) -> None:
    contracts_dir = repo_root / "src" / "contracts"
    for py_file in sorted(contracts_dir.rglob("*.py")):
        for mod in _extract_imported_roots(py_file):
            top = mod.split(".", maxsplit=1)[0]
            assert top not in FORBIDDEN_MODULES, f"{py_file.name} imported forbidden module {mod!r}"
            if top == "src":
                assert mod == "src.contracts" or mod.startswith("src.contracts."), (
                    f"{py_file.name} imported non-contract internal package {mod!r}"
                )


def test_pyproject_zero_jvm_law(repo_root: Path) -> None:
    pyproject = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["requires-python"] == ">=3.12,<3.13"
    assert pyproject["project"]["scripts"]["glassbox"] == "src.cli.main:app"

    all_deps: list[str] = list(pyproject["project"].get("dependencies", []))
    for group_deps in pyproject.get("dependency-groups", {}).values():
        all_deps.extend(group_deps)

    lowered = " ".join(all_deps).lower()
    for banned in FORBIDDEN_JVM_DEPS:
        assert banned not in lowered, f"Zero-JVM violation: found {banned!r} in pyproject.toml"
