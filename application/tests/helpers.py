"""Synthetic fixtures only: invented names, accounts and amounts. Checksum examples are public test numbers."""
from __future__ import annotations

import base64
import os
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

import openpyxl

PROJECT = Path(__file__).resolve().parents[1]
HOLDER = "MARIA TESTE SILVA"
ACCOUNT = "00112 233445"
START_BALANCE = 100000  # cents

HEADINGS = ["DATA MOV.", "DATA VALOR", "DESCRIÇÃO", "IMPORTÂNCIA", "SALDO CONTABILÍSTICO"]

# (date, description, amount in cents)
TXNS = [
    ("2026-11-16", "COMPRA 1234 PADARIA CENTRAL", -899),
    ("2026-11-17", "TRF. MARIA TESTE SILVA", 5000),
    ("2026-11-17", "PAGAMENTO NIF 123456789", -1250),
    ("2026-11-18", "TRF PT50000201231234567890154", -10000),
    ("2026-11-19", "MBWAY 912345678", -500),
    ("2026-11-20", "CARTAO 4111 1111 1111 1111", -100),
    ("2026-11-21", "CONTACTO joao.teste@example.pt", -200),
    ("2026-11-22", "COMPRA UBER TRIP", -123450),
    ("2026-11-23", "'; DROP TABLE statement; --", -300),
    ("2026-11-24", "REF 123456 DONATIVO LAR SANTA CASA", -400),
]


def pt(minor: int) -> str:
    sign = "-" if minor < 0 else ""
    euros, cents = divmod(abs(minor), 100)
    return f"{sign}{euros:,}".replace(",", ".") + f",{cents:02d}"


def make_workbook(path: Path, *, currency="EUR", headings=None, txns=None, holder=HOLDER, account=ACCOUNT,
                  amount_override=None, extra_rows=None) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Synthetic statement.xls"
    ws.append(["Balcão", "Produto da conta", "Moeda", "Nª Conta"])
    ws.append(["Lisboa", "CONTA TESTE", currency, account])
    ws.append(["Nome 1º Titular", "Movimentos", "Data/hora Consulta"])
    ws.append([holder, "De 2026-11-15 a 2026-11-24", datetime(2026, 11, 25, 11, 30, 0)])
    ws.append(["Saldo Contabilístico", "Saldo Descob. Autorizado", "Saldo Indisponível", "Saldo Cativo"])
    ws.append(["275,52", "0,00", "22,00", "0,00"])
    ws.append(["Saldo Autorizado", "Saldo Disponível"])
    ws.append(["0,00", "253,52"])
    ws.append(headings or HEADINGS)
    balance = START_BALANCE
    for i, (day, desc, amount) in enumerate(txns or TXNS):
        balance += amount
        d = datetime.fromisoformat(day)
        amt = amount_override if (amount_override and i == 0) else pt(amount)
        ws.append([d, d, desc, amt, pt(balance)])
    for row in extra_rows or []:
        ws.append(row)
    wb.save(path)
    return path


def key(b: int) -> str:
    return base64.urlsafe_b64encode(bytes([b]) * 32).decode().rstrip("=")


class Env:
    """A throw-away config directory, inbox, quarantine and SQLite database."""

    def __init__(self, region="PT", currency="EUR", profile="pt_montepio_v1", user_words=None, user_regex=None,
                 limits=None, pii_action=None, extra_user=""):
        self.tmp = Path(tempfile.mkdtemp(prefix="bse_test_"))
        self.cfg = self.tmp / "config"
        for d in ("profiles", "regions", "reference", "settings"):
            shutil.copytree(PROJECT / d, self.cfg / d)
        self.inbox, self.quarantine = self.tmp / "inbox", self.tmp / "quarantine"
        self.errors = self.tmp / "errors"
        self.db = self.tmp / "data" / "test.sqlite3"
        self.inbox.mkdir(); (self.tmp / "data").mkdir(mode=0o700)
        (self.cfg / "settings" / "dev.toml").write_text(f'''schema_version = 1
[environment]
name = "dev"
[database]
driver = "sqlite"
path = "{self.db.as_posix()}"
[files]
inbox = "{self.inbox.as_posix()}"
quarantine = "{self.quarantine.as_posix()}"
archive = "{(self.tmp / 'processed').as_posix()}"
errors = "{self.errors.as_posix()}"
duplicate = "{(self.tmp / 'Duplicate File').as_posix()}"
after_success = "keep"
[security]
require_enrolled_account = false
[pii]
allow_flag_only = true
[logging]
level = "WARNING"
''')
        rules = self.tmp / "pii_rules.user.toml"
        parts = ["schema_version = 1\n"]
        if user_words:
            parts.append('[[word_list]]\nid = "USR-TEST"\ncategory = "PERSON_NAME"\nwords = '
                         + str(list(user_words)).replace("'", '"') + "\nwhole_word = true\naction = \"redact\"\n")
        if user_regex:
            for i, (pat, act) in enumerate(user_regex):
                parts.append(f"[[regex]]\nid = \"USR-RX{i}\"\ncategory = \"CUSTOM\"\npattern = '{pat}'\naction = \"{act}\"\n")
        rules.write_text("".join(parts))
        rules.chmod(0o600)
        lim = "".join(f"{k} = {v}\n" for k, v in (limits or {}).items())
        self.user = self.tmp / "user_settings.toml"
        self.user.write_text(f'''schema_version = 1
[source]
region = "{region}"
currency = "{currency}"
profile = "{profile}"
[pii]
{'action = "' + pii_action + '"' if pii_action else ''}
rules_file = "{rules.as_posix()}"
[banks]
names = ["Montepio"]
{'[limits]' if lim else ''}
{lim}
{extra_user}
''')
        self.user.chmod(0o600)
        self.environ = {"BSE_ENV": "dev", "BSE_HMAC_KEY_ID": "ktest1", "BSE_HMAC_KEY": key(1),
                        "BSE_AUDIT_KEY": key(2)}

    def settings(self):
        from bse.settings import load_settings
        return load_settings(env="dev", user_path=self.user, config_dir=self.cfg, environ=self.environ)

    def context(self, settings=None):
        from bse.context import build_context
        return build_context(settings or self.settings())

    def run(self, filename, dry_run=False, environ=None):
        from bse.pipeline import run_extract
        s = self.settings()
        return run_extract(s, self.context(s), filename, dry_run=dry_run, environ=environ or self.environ)

    def migrate(self):
        from bse.persistence import open_repository
        repo = open_repository(self.settings().database)
        repo.migrate()
        repo.close()

    def workbook(self, name="statement.xlsx", **kw) -> Path:
        return make_workbook(self.inbox / name, **kw)

    def sql(self, query, params=()):
        con = sqlite3.connect(self.db)
        try:
            return con.execute(query, params).fetchall()
        finally:
            con.close()

    def db_bytes(self) -> bytes:
        return self.db.read_bytes()

    def cleanup(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


def zip_with_extra(src: Path, dest: Path, extra: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            zout.writestr(item, zin.read(item.filename))
        for name, data in extra.items():
            zout.writestr(name, data)
    return dest
