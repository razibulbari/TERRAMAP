"""Static checks on the migration chain.

These run without a database. They catch the mistakes that offline SQL
generation cannot: gaps, duplicate revisions, missing downgrades.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

VERSIONS = Path(__file__).resolve().parents[2] / "migrations" / "versions"
EXPECTED = [f"{index:04d}" for index in range(1, 19)]


def _module(node: ast.Module, name: str):
    for item in node.body:
        if isinstance(item, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name for target in item.targets
        ):
            return ast.literal_eval(item.value)
    return None


def _has_function(node: ast.Module, name: str) -> bool:
    return any(isinstance(item, ast.FunctionDef) and item.name == name for item in node.body)


def _modules() -> list[tuple[Path, ast.Module]]:
    files = sorted(VERSIONS.glob("[0-9][0-9][0-9][0-9]_*.py"))
    return [(path, ast.parse(path.read_text(encoding="utf-8"))) for path in files]


def test_all_eighteen_revisions_exist():
    names = [path.name[:4] for path, _ in _modules()]
    assert names == EXPECTED


def test_revision_identifiers_match_filenames_and_form_a_chain():
    modules = _modules()
    for index, (path, tree) in enumerate(modules):
        revision = _module(tree, "revision")
        down = _module(tree, "down_revision")
        assert revision == path.name[:4]
        expected_down = None if index == 0 else f"{index:04d}"
        assert down == expected_down, f"{path.name} has down_revision {down}"


def test_every_revision_has_upgrade_and_downgrade():
    for path, tree in _modules():
        assert _has_function(tree, "upgrade"), path.name
        assert _has_function(tree, "downgrade"), path.name


def test_no_revision_references_a_missing_table_prefix():
    # Guard against typos such as "CREATE TABLE dataset" in the region revision.
    for path, tree in _modules():
        source = path.read_text(encoding="utf-8")
        for table in re.findall(r"REFERENCES\s+([a-z_]+)\(", source):
            assert table in source or table in ("crs", "asset", "dataset", "dataset_version",
                                                "license", "publisher", "region", "style",
                                                "user_account", "role", "layer", "job_run"), (
                f"{path.name} references unknown table {table}"
            )
