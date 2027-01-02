"""AST and static invariant tests that block common security regressions in bse."""

from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

SRC_ROOT = Path(__file__).resolve().parents[1] / "src" / "bse"

# Match f-string SQL table interpolation inside SQL DML statements
SQL_DML_RX = re.compile(r"\b(?:SELECT|INSERT|UPDATE|DELETE|ALTER|DROP)\b", re.IGNORECASE)
DYNAMIC_TABLE_RX = re.compile(r"\b(?:FROM|INTO|UPDATE|TABLE)\s+\{([^}]+)\}", re.IGNORECASE)


class SecurityInvariantsTests(unittest.TestCase):
    def _python_files(self) -> list[Path]:
        return sorted(SRC_ROOT.rglob("*.py"))

    def test_no_stdlib_random_imports_in_production_code(self) -> None:
        # Prevent non-cryptographic random usage (MED-02); use secrets or secrets.SystemRandom.
        offenders: list[str] = []
        for path in self._python_files():
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name == "random" or alias.name.startswith("random."):
                            offenders.append(f"{path.relative_to(SRC_ROOT)}:{node.lineno}")
                elif isinstance(node, ast.ImportFrom) and node.module == "random":
                    offenders.append(f"{path.relative_to(SRC_ROOT)}:{node.lineno}")
        self.assertEqual(offenders, [], f"Forbidden stdlib random imports found: {offenders}")

    def test_f_string_sql_tables_use_identifier_validation(self) -> None:
        # Prevent unvalidated f-string SQL table interpolation (HIGH-01).
        allowed_prefixes = ("safe_", "table")
        offenders: list[str] = []
        for path in self._python_files():
            source = path.read_text(encoding="utf-8")
            for lineno, line in enumerate(source.splitlines(), start=1):
                if not SQL_DML_RX.search(line):
                    continue
                for m in DYNAMIC_TABLE_RX.finditer(line):
                    expr = m.group(1).strip()
                    if not expr.startswith(allowed_prefixes):
                        offenders.append(f"{path.relative_to(SRC_ROOT)}:{lineno} -> {expr}")
        self.assertEqual(offenders, [], f"Unvalidated SQL table interpolation found: {offenders}")
