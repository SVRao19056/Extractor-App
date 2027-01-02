"""Enforces the hashing rules in docs/security_policy.md."""

import ast
import re
import tomllib
import unittest
from pathlib import Path

from bse.identity.crypto import PasswordHasher

REPO = Path(__file__).resolve().parents[2]
BANNED_MODULES = {"bcrypt", "passlib", "crypt", "Crypto", "nacl"}
APPROVED = {"sha256", "sha3_256", "sha512", "blake2b"}
# Places that may hash without a key: integrity of data that is not secret.
UNKEYED = {
    ("reader.py", "sha256_file"),
    ("settings.py", "digest"),
    ("persistence/base.py", "_migrations"),
}
SHA1_EXCEPTION = ("identity/crypto.py", "totp_code")
RANDOM_ALLOWED = {"identity/errors.py"}  # retry timing jitter only


def violations(source: str, path: str) -> list[str]:
    tree = ast.parse(source)
    found = []

    def visit(node, function):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = node.name
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = (
                [node.module or ""]
                if isinstance(node, ast.ImportFrom)
                else [a.name for a in node.names]
            )
            for name in (n.split(".")[0] for n in names):
                if name in BANNED_MODULES:
                    found.append(f"{path}: library {name} is not approved")
                if name == "random" and path not in RANDOM_ALLOWED:
                    found.append(f"{path}: use secrets, not random")
                if name in ("hashlib", "hmac") and (
                    isinstance(node, ast.ImportFrom) or any(a.asname for a in node.names)
                ):
                    found.append(f"{path}: import {name} plainly so that its use can be checked")
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "hashlib"
        ):
            exception = node.attr == "sha1" and (path, function) == SHA1_EXCEPTION
            if node.attr not in APPROVED and not exception:
                found.append(f"{path}: hashlib.{node.attr} is not approved")
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "hashlib"
            and node.func.attr in APPROVED - {"blake2b"}
            and (path, function) not in UNKEYED
        ):
            found.append(f"{path}: unkeyed {node.func.attr} in {function}")
        for child in ast.iter_child_nodes(node):
            visit(child, function)

    visit(tree, "<module>")
    return found


class SecurityPolicyTests(unittest.TestCase):
    # Every source file follows the approved libraries and algorithms.
    def test_source_follows_the_hashing_policy(self):
        package = REPO / "application" / "src" / "bse"
        files = [(p, p.relative_to(package).as_posix()) for p in package.rglob("*.py")]
        files += [(p, f"scripts/{p.name}") for p in (REPO / "scripts").glob("*.py")]
        self.assertGreater(len(files), 30)
        self.assertEqual(
            [], [v for p, name in files for v in violations(p.read_text(encoding="utf-8"), name)]
        )

    # The scan itself catches what it is meant to catch.
    def test_scan_detects_violations(self):
        for bad in (
            "import bcrypt",
            "import random",
            "from hashlib import md5",
            "import hashlib\nhashlib.md5(b'')",
            "import hashlib\nhashlib.sha256(b'code')",
            "import hmac, hashlib\nhmac.new(k, m, hashlib.sha1)",
            "import hashlib\nhashlib.new('md5')",
        ):
            self.assertTrue(violations(bad, "new.py"), bad)
        self.assertEqual(
            [], violations("import hmac, hashlib\nhmac.new(k, m, hashlib.sha256)", "new.py")
        )

    # Passwords use Argon2id with a salt of at least 16 bytes.
    def test_password_hashing_parameters(self):
        hasher = PasswordHasher()._hasher
        encoded = PasswordHasher().hash("synthetic-password")
        self.assertTrue(encoded.startswith("$argon2id$"))
        self.assertGreaterEqual(hasher.salt_len, 16)

    # Every runtime dependency is pinned with a hash, as the project file says.
    def test_dependencies_are_locked(self):
        app = REPO / "application"
        project = tomllib.loads((app / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        lock = (app / "requirements.lock").read_text(encoding="utf-8").replace("\\\n", " ")
        for requirement in project["dependencies"]:
            name = re.split(r"[^A-Za-z0-9_.-]", requirement, maxsplit=1)[
                0
            ]  # without version or marker
            found = re.search(rf"(?im)^{re.escape(name)}==\S+.*--hash=sha256:", lock)
            self.assertIsNotNone(found, f"{name} is not locked with a hash")


class IdentityNdocPolicyTests(unittest.TestCase):
    """Enforces SEC-DOC-01 NDOC module header tags across bse.identity."""

    REQUIRED_TAGS = ("File:", "Module:", "Purpose:", "Inputs:", "Outputs:")

    def test_identity_modules_declare_ndoc_headers(self) -> None:
        identity_dir = Path(__file__).resolve().parents[1] / "src" / "bse" / "identity"
        py_files = sorted(identity_dir.glob("*.py"))
        self.assertTrue(py_files, f"No Python modules found under {identity_dir}")

        for path in py_files:
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(path))
            docstring = ast.get_docstring(tree, clean=False) or ""
            for tag in self.REQUIRED_TAGS:
                self.assertIn(
                    tag,
                    docstring,
                    f"{path.name} module docstring is missing required NDOC tag {tag!r}",
                )


if __name__ == "__main__":
    unittest.main()
