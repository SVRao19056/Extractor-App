"""M1: layered settings with an allow-list for the user layer (ADR-04, SEC-10)."""

from __future__ import annotations

import base64
import copy
import dataclasses
import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .configfile import find_config, parse_config
from .errors import BseError

ENVIRONMENTS = ("dev", "test", "staging", "prod")
LIMIT_KEYS = (
    "max_file_bytes",
    "max_uncompressed_bytes",
    "max_zip_entries",
    "max_compression_ratio",
    "max_rows",
    "max_columns",
    "max_cell_chars",
    "max_description_chars",
)
MAX_BACKUP_RETAIN = 1000  # Maximum number of environment-specific database backups retained.
MAX_STATEMENTS_PER_HOUR = 1000  # Upper bound for configured statement throughput.
MAX_POLL_SECONDS = 3600  # Maximum watcher polling interval.
MIN_HASH_TOKEN_LENGTH = 8  # Minimum configured hexadecimal token length.
MAX_HASH_TOKEN_LENGTH = 32  # Maximum configured hexadecimal token length.
MIN_PII_WORD_LENGTH = 2  # Minimum PII seed word length.

# keys allowed in the base and environment layers
SECTION_KEYS: dict[str, frozenset[str]] = {
    "environment": frozenset({"name"}),
    "database": frozenset(
        {
            "driver",
            "path",
            "host",
            "port",
            "dbname",
            "user",
            "sslmode",
            "sslrootcert",
            "backup_retain",
        }
    ),
    "files": frozenset({"inbox", "quarantine", "archive", "errors", "duplicate", "after_success"}),
    "reports": frozenset({"directory", "folder"}),
    "watcher": frozenset({"poll_seconds"}),
    "pii": frozenset({"action", "allow_flag_only", "seed_min_part_len"}),
    "logging": frozenset({"level"}),
    "limits": frozenset(LIMIT_KEYS),
    "validation": frozenset({"reconcile", "period"}),
    "security": frozenset({"require_enrolled_account", "max_statements_per_hour"}),
    "hashing": frozenset({"token_hex_len"}),
}
# keys allowed in the user layer (SEC-10); limits may only be lowered
USER_KEYS: dict[str, frozenset[str]] = {
    "source": frozenset({"region", "currency", "profile", "overrides"}),
    "pii": frozenset({"action", "rules_file"}),
    "banks": frozenset({"names", "source"}),
    "limits": frozenset(LIMIT_KEYS),
}
MAX_CONFIG_BYTES = 1_048_576


@dataclass(frozen=True)
class Settings:
    env: str
    database: dict
    files: dict
    reports: dict
    watcher: dict
    logging: dict
    limits: dict
    validation: dict
    pii: dict
    hashing: dict
    source: dict
    user_rules_file: Path | None
    config_dir: Path
    user_settings_path: Path
    warnings: tuple = field(default_factory=tuple)
    banks: tuple = ()
    bank_sources: dict = field(default_factory=dict)
    security: dict = field(
        default_factory=lambda: {"require_enrolled_account": True, "max_statements_per_hour": 30}
    )

    def public_dict(self) -> dict:
        """Effective non-secret settings (no keys, no passwords: those never enter settings)."""
        return {
            "env": self.env,
            "database": self.database,
            "files": self.files,
            "reports": self.reports,
            "watcher": self.watcher,
            "logging": self.logging,
            "limits": self.limits,
            "validation": self.validation,
            "pii": {k: v for k, v in self.pii.items()},
            "hashing": self.hashing,
            "source": self.source,
        }

    def digest(self, extras: dict | None = None) -> str:
        payload = json.dumps(
            {"s": self.public_dict(), "x": extras or {}},
            sort_keys=True,
            ensure_ascii=True,
            default=str,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def check_perms(path: Path, *, private: bool = False) -> None:
    """Refuse group/world-writable files (and, for private files, group/world-readable ones)."""
    if os.name == "nt":
        return
    mode = path.stat().st_mode
    if mode & 0o022 or (private and mode & 0o077):
        raise BseError("E-CFG-FILE-PERMS", f"{path.name} permissions too open")


def read_config(path: Path, *, private: bool = False, must_exist: bool = True) -> dict:
    if not path.is_file():
        if must_exist:
            raise BseError("E-CFG-MISSING", f"{path.name} not found")
        return {}
    if path.stat().st_size > MAX_CONFIG_BYTES:
        raise BseError("E-CFG-FILE-PERMS", f"{path.name} too large")
    if private:
        check_perms(path, private=True)
    try:
        data = parse_config(path)
    except ValueError:
        raise BseError("E-CFG-MISSING", f"{path.name} is not a valid configuration file") from None
    if data.get("schema_version") != 1:
        raise BseError("E-CFG-UNKNOWN-KEY", f"{path.name} schema_version must be 1")
    return data


def _check_keys(data: dict, allowed: dict[str, frozenset[str]], where: str) -> None:
    for section, value in data.items():
        if section == "schema_version":
            continue
        if section not in allowed or not isinstance(value, dict):
            raise BseError(
                "E-CFG-UNKNOWN-KEY" if where != "user" else "E-CFG-NOT-ALLOWED",
                f"section [{section}] in {where} layer",
            )
        for key in value:
            if key not in allowed[section]:
                raise BseError(
                    "E-CFG-UNKNOWN-KEY" if where != "user" else "E-CFG-NOT-ALLOWED",
                    f"key {section}.{key} in {where} layer",
                )


def _merge(dst: dict, src: dict) -> dict:
    for key, value in src.items():
        if key == "schema_version":
            continue
        if isinstance(value, dict):
            _merge(dst.setdefault(key, {}), value)
        else:
            dst[key] = value
    return dst


def _expand(value):
    return os.path.expanduser(value) if isinstance(value, str) else value


def _validate_database(db, bad):
    if db.get("driver") == "sqlite":
        if not db.get("path"):
            raise BseError("E-CFG-MISSING", "database.path")
    elif db.get("driver") == "postgres":
        for k in ("host", "dbname", "user"):
            if not db.get(k):
                raise BseError("E-CFG-MISSING", f"database.{k}")
        local = db.get("host") in ("localhost", "127.0.0.1", "::1")
        if db.get("sslmode") != "verify-full" and not (db.get("sslmode") == "disable" and local):
            raise bad("database.sslmode must be verify-full (SEC-08)")
    else:
        raise BseError("E-CFG-MISSING", "database.driver must be sqlite or postgres")
    retain = db.setdefault("backup_retain", 10)
    if (
        not isinstance(retain, int)
        or isinstance(retain, bool)
        or not 1 <= retain <= MAX_BACKUP_RETAIN
    ):
        raise bad("database.backup_retain must be an integer from 1 to 1000")


def _validate_files(files, reports, bad):
    for k in ("inbox", "quarantine", "after_success"):
        if not files.get(k):
            raise BseError("E-CFG-MISSING", f"files.{k}")
    if files["after_success"] not in ("keep", "delete", "archive"):
        raise bad("files.after_success")
    if files["after_success"] == "archive" and not files.get("archive"):
        raise BseError("E-CFG-MISSING", "files.archive")
    files.setdefault("errors", files["quarantine"])
    files.setdefault(
        "duplicate", str(Path(files["quarantine"]).expanduser().parent / "Duplicate File")
    )
    if not reports.get("directory") or not reports.get("folder"):
        raise BseError("E-CFG-MISSING", "reports.directory and reports.folder")
    if Path(reports["folder"]).name != reports["folder"] or reports["folder"] in ("", ".", ".."):
        raise bad("reports.folder must be one folder name")


def _validate(cfg: dict, env: str) -> None:
    bad = lambda msg: BseError("E-CFG-NOT-ALLOWED", msg)  # noqa: E731
    if cfg.get("environment", {}).get("name") != env:
        raise bad("environment.name does not match selected environment")
    db = cfg.get("database", {})
    _validate_database(db, bad)
    security = cfg.setdefault("security", {})
    security.setdefault("require_enrolled_account", True)
    limit = security.setdefault("max_statements_per_hour", 30)
    if (
        not isinstance(security["require_enrolled_account"], bool)
        or not isinstance(limit, int)
        or isinstance(limit, bool)
        or not 1 <= limit <= MAX_STATEMENTS_PER_HOUR
    ):
        raise bad("security settings are invalid")
    reports = cfg.get("reports", {})
    _validate_files(cfg.get("files", {}), reports, bad)
    poll_seconds = cfg.get("watcher", {}).get("poll_seconds")
    if (
        not isinstance(poll_seconds, int)
        or isinstance(poll_seconds, bool)
        or not 1 <= poll_seconds <= MAX_POLL_SECONDS
    ):
        raise bad("watcher.poll_seconds must be an integer from 1 to 3600")
    pii = cfg.get("pii", {})
    if pii.get("action") not in ("redact", "flag"):
        raise bad("pii.action")
    if pii["action"] == "flag" and not pii.get("allow_flag_only", False):
        raise bad("pii.action=flag is not permitted in this environment")
    if (
        not isinstance(pii.get("seed_min_part_len"), int)
        or pii["seed_min_part_len"] < MIN_PII_WORD_LENGTH
    ):
        raise bad("pii.seed_min_part_len")
    if cfg.get("logging", {}).get("level") not in ("DEBUG", "INFO", "WARNING", "ERROR"):
        raise bad("logging.level")
    for k in ("reconcile", "period"):
        if cfg.get("validation", {}).get(k) not in ("warn", "reject", "off"):
            raise bad(f"validation.{k}")
    hexlen = cfg.get("hashing", {}).get("token_hex_len")
    if not isinstance(hexlen, int) or not MIN_HASH_TOKEN_LENGTH <= hexlen <= MAX_HASH_TOKEN_LENGTH:
        raise bad("hashing.token_hex_len must be 8..32")
    for k in LIMIT_KEYS:
        v = cfg.get("limits", {}).get(k)
        if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
            raise bad(f"limits.{k}")


def load_settings(
    env: str | None = None,
    user_path: str | os.PathLike | None = None,
    config_dir: str | os.PathLike | None = None,
    environ=None,
) -> Settings:
    environ = os.environ if environ is None else environ
    env = env or environ.get("BSE_ENV")
    if env not in ENVIRONMENTS:
        raise BseError(
            "E-CFG-MISSING",
            "environment not selected (use --env or BSE_ENV: dev|test|staging|prod)",
        )
    cdir = Path(
        config_dir or environ.get("BSE_CONFIG_DIR") or Path(__file__).resolve().parents[2]
    ).resolve()

    cfg: dict = {}
    base = read_config(find_config(cdir / "settings", "base"))
    _check_keys(base, SECTION_KEYS, "base")
    _merge(cfg, copy.deepcopy(base))
    envfile = read_config(find_config(cdir / "settings", env))
    _check_keys(envfile, SECTION_KEYS, "environment")
    _merge(cfg, copy.deepcopy(envfile))

    upath = Path(
        os.path.expanduser(
            str(
                user_path
                or environ.get("BSE_USER_SETTINGS")
                or find_config(Path(os.path.expanduser("~/.config/bse")), "user_settings")
            )
        )
    )
    user = read_config(upath, private=False)
    check_perms(upath)
    _check_keys(user, USER_KEYS, "user")

    # user layer: pii.action, limits (lower only); source and rules_file are kept apart
    warnings = []
    for key, value in user.get("pii", {}).items():
        if key == "action":
            cfg["pii"]["action"] = value
    for key, value in user.get("limits", {}).items():
        if (
            not isinstance(value, int)
            or isinstance(value, bool)
            or value <= 0
            or value > cfg["limits"][key]
        ):
            raise BseError("E-CFG-NOT-ALLOWED", f"limits.{key} may only be lowered")
        cfg["limits"][key] = value

    for section in ("database", "files", "reports"):
        for k, v in list(cfg.get(section, {}).items()):
            cfg[section][k] = _expand(v)
    _validate(cfg, env)

    banks = user.get("banks", {}).get("names", [])
    if not isinstance(banks, list) or any(not isinstance(b, str) or not b.strip() for b in banks):
        raise BseError("E-CFG-NOT-ALLOWED", "banks.names must be a list of names")
    bank_sources = _bank_sources(user.get("banks", {}).get("source", {}), banks)
    default = user.get("source")
    if default is None and banks and all(name in bank_sources for name in banks):
        default = bank_sources[banks[0]]  # every bank has its own: no shared default needed
    source = _source_block(default or {}, "source")
    if cfg["pii"]["action"] == "flag":
        warnings.append("W-PII-FLAG-ONLY")
    rules = user.get("pii", {}).get("rules_file")
    return Settings(
        env=env,
        database=cfg["database"],
        files=cfg["files"],
        reports=cfg["reports"],
        watcher=cfg["watcher"],
        logging=cfg["logging"],
        limits=cfg["limits"],
        validation=cfg["validation"],
        pii=cfg["pii"],
        hashing=cfg["hashing"],
        source=source,
        user_rules_file=Path(os.path.expanduser(rules)) if rules else None,
        config_dir=cdir,
        user_settings_path=upath,
        bank_sources=bank_sources,
        warnings=tuple(warnings),
        banks=tuple(banks),
        security=dict(
            cfg.get("security") or {"require_enrolled_account": True, "max_statements_per_hour": 30}
        ),
    )


def _source_block(value, where: str) -> dict:
    """Region, currency, layout profile and locale overrides of statements."""
    if not isinstance(value, dict) or set(value) - USER_KEYS["source"]:
        raise BseError("E-CFG-NOT-ALLOWED", f"unknown key in [{where}]")
    block = dict(value)
    for key in ("region", "currency", "profile"):
        if not block.get(key):
            raise BseError("E-CFG-MISSING", f"{where}.{key} (set it in user settings)")
    block.setdefault("overrides", {})
    return block


def _bank_sources(tables, banks: list) -> dict:
    """[banks.source."<name>"] tables, one per bank that differs from [source]."""
    if not isinstance(tables, dict) or set(tables) - set(banks):
        raise BseError(
            "E-CFG-NOT-ALLOWED", "[banks.source] may only name banks listed in banks.names"
        )
    return {name: _source_block(table, f'banks.source."{name}"') for name, table in tables.items()}


def for_bank(settings: Settings, name: str) -> Settings:
    """The settings as they apply to one bank's statements."""
    source = settings.bank_sources.get(name)
    return dataclasses.replace(settings, source=source) if source else settings


_KEY_ID = re.compile(r"^[a-z0-9_-]{3,32}$")


@dataclass(frozen=True)
class Keys:
    hmac_key: bytes
    hmac_key_id: str
    audit_key: bytes

    def __repr__(self) -> str:  # never print key material
        return f"Keys(hmac_key_id={self.hmac_key_id!r})"


def _decode_key(raw: str | None, name: str) -> bytes:
    if not raw:
        raise BseError("E-KEY-MISSING", name)
    try:
        key = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    except Exception:
        raise BseError("E-KEY-WEAK", f"{name} is not base64url") from None
    if len(key) < MAX_HASH_TOKEN_LENGTH:
        raise BseError("E-KEY-WEAK", f"{name} shorter than 32 bytes")
    return key


def load_keys(environ=None) -> Keys:
    environ = os.environ if environ is None else environ
    key_id = environ.get("BSE_HMAC_KEY_ID", "")
    if not _KEY_ID.match(key_id):
        raise BseError("E-KEY-MISSING", "BSE_HMAC_KEY_ID")
    hmac_key = _decode_key(environ.get("BSE_HMAC_KEY"), "BSE_HMAC_KEY")
    audit_key = _decode_key(environ.get("BSE_AUDIT_KEY"), "BSE_AUDIT_KEY")
    if hmac_key == audit_key:
        raise BseError("E-KEY-WEAK", "hmac and audit keys must differ")
    return Keys(hmac_key, key_id, audit_key)
