"""The DERIVED_ rule codes stay in the vocabulary and in the namespace."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

from app.modules.catalog.derived_validation import DERIVED_RULE_CODES, VERDICTS


def _migration():
    path = (
        Path(__file__).resolve().parents[2]
        / "migrations"
        / "versions"
        / "0016_derived_adoption.py"
    )
    spec = importlib.util.spec_from_file_location("migration_0016", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.NAMESPACE_PATTERN


def test_derived_codes_are_unique_and_namespaced():
    pattern = _migration()
    assert len(DERIVED_RULE_CODES) == len(set(DERIVED_RULE_CODES))
    for code in DERIVED_RULE_CODES:
        assert code.startswith("DERIVED_")
        assert re.fullmatch(pattern, code), code


def test_verdicts_are_the_documented_five():
    assert set(VERDICTS) == {
        "valid",
        "valid_with_warnings",
        "invalid",
        "unsupported",
        "unable_to_verify",
    }
