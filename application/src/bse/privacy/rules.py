"""M5: PII rules: built-in, region pack and user rules (FR-08, SEC-11, SEC-13)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import unicodedata
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from ..errors import BseError
from ..settings import read_config
from . import checksums

PRIORITY = {
    "seed": 100,
    "checksum": 80,
    "region": 60,
    "builtin": 40,
    "user_word": 30,
    "user_regex": 20,
    "weak": 10,
}
MAX_USER_REGEXES = 100  # Limit configured regex rules to bound startup and scan cost.
MAX_WORDS_PER_RULE = 5000  # Limit each user word-list rule to a bounded in-memory size.
MIN_WORD_LENGTH = 2  # Shortest word accepted in a user-provided PII rule.
MAX_WORD_LENGTH = 80  # Longest word accepted in a user-provided PII rule.
MAX_REGEX_LENGTH = 200  # Maximum configured regex source length.
REGEX_PATTERN_ARG_INDEX = 5  # Position of pattern in legacy RegexRule arguments.
REGEX_FLAGS_ARG_INDEX = 6  # Position of flags in legacy RegexRule arguments.
REGEX_GROUP_ARG_INDEX = 7  # Position of group in legacy RegexRule arguments.
CHECKSUM_KIND_ARG_INDEX = 5  # Position of checksum kind in legacy arguments.
CHECKSUM_PREFIXES_ARG_INDEX = 6  # Position of personal prefixes in legacy arguments.
WORD_LIST_ARG_INDEX = 5  # Position of word list in legacy arguments.
WHOLE_WORD_ARG_INDEX = 6  # Position of whole-word flag in legacy arguments.
CATEGORIES = {
    "PERSON_NAME",
    "TAX_ID",
    "BANK_ACCOUNT",
    "PHONE",
    "EMAIL",
    "CARD",
    "ADDRESS_PART",
    "ACCOUNT_LIKE",
    "CUSTOM",
}
_USER_ID = re.compile(r"^USR-[A-Z0-9_-]{1,40}$")
_NESTED_QUANT = re.compile(r"\((?:[^()\\]|\\.)*[+*](?:[^()\\]|\\.)*\)\s*(?:[+*]|\{\d)")
_BACKREF = re.compile(r"\\[1-9]|\(\?P=")
_FLAGS = {"IGNORECASE": re.IGNORECASE, "MULTILINE": re.MULTILINE}


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    rule_id: str
    source: str  # builtin | region | header_seed | user
    category: str
    action: str  # redact | flag
    priority: int


def fold(text: str) -> str:
    """Length-preserving fold: base letter of NFD, lower case (accent and case insensitive matching)."""
    out = []
    for ch in text:
        base = unicodedata.normalize("NFD", ch)[0].lower()
        out.append(base[0] if base else ch)
    return "".join(out)


class PiiRule(ABC):
    def __init__(self, rule_id: str, category: str, source: str, action: str, priority: int):
        self.rule_id, self.category, self.source, self.action, self.priority = (
            rule_id,
            category,
            source,
            action,
            priority,
        )

    @abstractmethod
    def find(self, text: str, folded: str) -> list[Span]: ...

    def _span(self, s: int, e: int) -> Span:
        return Span(s, e, self.rule_id, self.source, self.category, self.action, self.priority)


class RegexRule(PiiRule):
    def __init__(self, *args):
        rule_id, category, source, action, priority, pattern = args[: REGEX_PATTERN_ARG_INDEX + 1]
        flags = args[REGEX_FLAGS_ARG_INDEX] if len(args) > REGEX_FLAGS_ARG_INDEX else 0
        group = args[REGEX_GROUP_ARG_INDEX] if len(args) > REGEX_GROUP_ARG_INDEX else None
        super().__init__(rule_id, category, source, action, priority)
        self.rx = re.compile(pattern, flags | re.ASCII if source != "user" else flags)
        self.pattern, self.group = pattern, group

    def find(self, text, folded):
        spans = []
        for m in self.rx.finditer(text):
            s, e = m.span(self.group) if self.group else m.span()
            if e > s:
                spans.append(self._span(s, e))
        return spans


class ChecksumRule(PiiRule):
    """Candidate regex plus a validator, so a random digit run is not reported."""

    def __init__(self, *args):
        rule_id, category, source, action, priority, kind = args[: CHECKSUM_KIND_ARG_INDEX + 1]
        personal_prefixes = (
            args[CHECKSUM_PREFIXES_ARG_INDEX] if len(args) > CHECKSUM_PREFIXES_ARG_INDEX else ()
        )
        super().__init__(rule_id, category, source, action, priority)
        self.kind, self.prefixes = kind, tuple(personal_prefixes)
        self.rx = {
            "nif": re.compile(r"(?<!\d)\d{9}(?!\d)", re.ASCII),
            "nib": re.compile(r"(?<!\d)\d(?:[ ]?\d){20}(?!\d)", re.ASCII),
            "iban": re.compile(
                r"(?<![A-Za-z0-9])[A-Za-z]{2}\d{2}(?: ?[A-Za-z0-9]){11,30}", re.ASCII
            ),
            "pan": re.compile(r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)", re.ASCII),
            "aba": re.compile(r"(?<!\d)\d{9}(?!\d)", re.ASCII),
            "aadhaar": re.compile(r"(?<!\d)[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?!\d)", re.ASCII),
        }[kind]

    def find(self, text, folded):
        spans = []
        for m in self.rx.finditer(text):
            raw = m.group()
            if self.kind == "nif":
                if raw[0] in self.prefixes and checksums.nif_ok(raw):
                    spans.append(self._span(*m.span()))
            elif self.kind in ("aba", "aadhaar"):
                digits = re.sub(r"[ -]", "", raw)
                if getattr(checksums, f"{self.kind}_ok")(digits):
                    spans.append(self._span(*m.span()))
            elif self.kind == "nib":
                if checksums.nib_ok(raw.replace(" ", "")):
                    spans.append(self._span(*m.span()))
            elif self.kind == "pan":
                if checksums.luhn_ok(re.sub(r"[ -]", "", raw)):
                    spans.append(self._span(*m.span()))
            else:  # iban: the candidate may run into following words, so find the longest valid prefix
                idx = [m.start() + i for i, c in enumerate(raw) if c != " "]
                chars = [c for c in raw if c != " "]
                for n in range(min(34, len(chars)), 14, -1):
                    if checksums.iban_ok("".join(chars[:n])):
                        spans.append(self._span(idx[0], idx[n - 1] + 1))
                        break
        return spans


class WordListRule(PiiRule):
    def __init__(self, *args):
        rule_id, category, source, action, priority, words = args[: WORD_LIST_ARG_INDEX + 1]
        whole_word = args[WHOLE_WORD_ARG_INDEX] if len(args) > WHOLE_WORD_ARG_INDEX else True
        super().__init__(rule_id, category, source, action, priority)
        folded = sorted(
            {re.sub(r"\s+", " ", fold(w).strip()) for w in words if w and w.strip()},
            key=len,
            reverse=True,
        )
        self.empty = not folded
        alt = "|".join(r"\s+".join(re.escape(p) for p in w.split(" ")) for w in folded)
        pat = rf"(?<!\w)(?:{alt})(?!\w)" if whole_word else rf"(?:{alt})"
        self.rx = re.compile(pat) if not self.empty else None

    def find(self, text, folded):
        if self.empty:
            return []
        return [self._span(*m.span()) for m in self.rx.finditer(folded)]


def builtin_rules() -> list[PiiRule]:
    p = PRIORITY
    return [
        RegexRule(
            "BI-EMAIL",
            "EMAIL",
            "builtin",
            "redact",
            p["builtin"],
            r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}",
        ),
        ChecksumRule("BI-IBAN", "BANK_ACCOUNT", "builtin", "redact", p["checksum"], "iban"),
        ChecksumRule("BI-PAN", "CARD", "builtin", "redact", p["checksum"], "pan"),
        RegexRule(
            "BI-PHONE-INTL",
            "PHONE",
            "builtin",
            "redact",
            p["builtin"],
            r"(?<!\w)\+\d{1,3}[ .\-]?\d(?:[ .\-]?\d){6,12}(?!\d)",
        ),
        RegexRule(
            "BI-LONGDIGITS",
            "ACCOUNT_LIKE",
            "builtin",
            "flag",
            p["weak"],
            r"(?<![\w./-])\d{9,}(?![\w./-])",
        ),
    ]


def region_rules(pack_rules) -> list[PiiRule]:
    rules: list[PiiRule] = []
    for r in pack_rules:
        if not r.get("enabled", True):
            continue
        rid, cat, act = r["id"], r["category"], r.get("action", "redact")
        if cat not in CATEGORIES or act not in ("redact", "flag"):
            raise BseError("E-PII-RULE-INVALID", f"region rule {rid}")
        if r["type"] == "checksum":
            rules.append(
                ChecksumRule(
                    rid,
                    cat,
                    "region",
                    act,
                    PRIORITY["checksum"],
                    r["kind"],
                    r.get("personal_prefixes", ()),
                )
            )
        elif r["type"] == "regex":
            rules.append(
                RegexRule(
                    rid, cat, "region", act, PRIORITY["region"], r["pattern"], 0, r.get("group")
                )
            )
        else:
            raise BseError("E-PII-RULE-INVALID", f"region rule {rid}")
    return rules


_CHILD = r"""
import json, re, sys, time
items = json.load(sys.stdin)
probes = ["a" * 256 + "!", "ab" * 128 + "!", "1" * 256 + "x", " " * 256 + "x", "a1 " * 85 + "!"]
for rid, pattern, flags in items:
    rx = re.compile(pattern, flags)
    t0 = time.perf_counter()
    for s in probes:
        rx.search(s)
    print(rid, "slow" if time.perf_counter() - t0 > 0.05 * len(probes) else "ok", flush=True)
"""


def _probe_regexes(items: list[tuple[str, str, int]]) -> None:
    """Run user regexes against adversarial strings in a child process with a hard timeout (RISK-10)."""
    if not items:
        return
    try:
        done = subprocess.run(
            [sys.executable, "-I", "-c", _CHILD],
            check=False,
            input=json.dumps(items),
            text=True,
            capture_output=True,
            timeout=5,
        )
        lines = dict(line.split() for line in done.stdout.splitlines() if line.strip())
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or b""
        out = out.decode() if isinstance(out, bytes) else out
        finished = {line.split()[0] for line in out.splitlines() if line.strip()}
        culprit = next((rid for rid, _, _ in items if rid not in finished), items[0][0])
        raise BseError("E-PII-RULE-UNSAFE", f"rule {culprit} did not finish in time") from None
    bad = [rid for rid, _, _ in items if lines.get(rid) != "ok"]
    if bad:
        raise BseError("E-PII-RULE-UNSAFE", f"rule {bad[0]} is too slow or invalid")


def _add_word_rules(wl, rules, ids, bad):
    for w in wl:
        rid, cat, act = w.get("id", ""), w.get("category", "CUSTOM"), w.get("action", "redact")
        if (
            not _USER_ID.match(rid)
            or rid in ids
            or cat not in CATEGORIES
            or act not in ("redact", "flag")
        ):
            raise bad(f"word list {rid or '?'}")
        words = w.get("words", [])
        if (
            not isinstance(words, list)
            or len(words) > MAX_WORDS_PER_RULE
            or any(
                not isinstance(x, str) or not MIN_WORD_LENGTH <= len(x.strip()) <= MAX_WORD_LENGTH
                for x in words
            )
        ):
            raise bad(f"word list {rid} limits")
        ids.add(rid)
        rules.append(
            WordListRule(
                rid, cat, "user", act, PRIORITY["user_word"], words, bool(w.get("whole_word", True))
            )
        )


def _add_regex_rules(rx, rules, ids, probe, bad):
    for r in rx:
        rid, cat, act = r.get("id", ""), r.get("category", "CUSTOM"), r.get("action", "redact")
        pat = r.get("pattern", "")
        if (
            not _USER_ID.match(rid)
            or rid in ids
            or cat not in CATEGORIES
            or act not in ("redact", "flag")
        ):
            raise bad(f"regex {rid or '?'}")
        if not isinstance(pat, str) or not 1 <= len(pat) <= MAX_REGEX_LENGTH:
            raise bad(f"regex {rid} length")
        if _NESTED_QUANT.search(pat) or _BACKREF.search(pat):
            raise BseError(
                "E-PII-RULE-UNSAFE", f"rule {rid} uses nested quantifiers or back-references"
            )
        flags = 0
        for name in r.get("flags", []):
            if name not in _FLAGS:
                raise bad(f"regex {rid} flag")
            flags |= _FLAGS[name]
        try:
            rules.append(
                RegexRule(rid, cat, "user", act, PRIORITY["user_regex"], pat, flags, r.get("group"))
            )
        except re.error:
            raise bad(f"regex {rid} does not compile") from None
        ids.add(rid)
        probe.append((rid, pat, int(flags)))


def user_rules(path: Path | None) -> list[PiiRule]:
    if path is None:
        return []
    data = read_config(path, private=True)
    rules: list[PiiRule] = []
    ids: set[str] = set()
    probe: list[tuple[str, str, int]] = []
    bad = lambda m: BseError("E-PII-RULE-INVALID", m)  # noqa: E731
    for key in data:
        if key not in ("schema_version", "word_list", "regex"):
            raise BseError("E-CFG-UNKNOWN-KEY", f"pii rules file section [{key}]")
    rx = data.get("regex", [])
    if len(rx) > MAX_USER_REGEXES:
        raise bad("more than 100 regular expressions")
    _add_word_rules(data.get("word_list", []), rules, ids, bad)
    _add_regex_rules(rx, rules, ids, probe, bad)
    _probe_regexes(probe)
    return rules
