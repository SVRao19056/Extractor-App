"""M5: PII scanner. Findings never store the matched text (FR-08)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .hasher import PiiHasher
from .rules import PRIORITY, PiiRule, Span, WordListRule, fold

MIN_ACCOUNT_DIGITS = 6  # Minimum digit count needed to add a seed account variant.


@dataclass(frozen=True)
class Finding:
    rule_id: str
    source: str
    category: str
    start: int
    end: int
    action: str
    token: str | None


@dataclass
class ScanResult:
    text: str
    findings: list[Finding] = field(default_factory=list)


class PiiScanner:
    def __init__(
        self,
        rules: list[PiiRule],
        hasher: PiiHasher,
        global_action: str = "redact",
        min_part_len: int = 4,
    ):
        self._rules = list(rules)
        self._hasher = hasher
        self._token = re.compile(rf"\[PII:[A-Z0-9_]+:[0-9a-f]{{{hasher.token_hex_len}}}\]")
        self._flag_all = global_action == "flag"
        self._min_part = min_part_len
        self._seed_words: dict[str, list[str]] = {}
        self._seed_rules: list[PiiRule] = []

    def add_seed_name(self, name: str) -> None:
        """Header holder name: the full name plus each name part that is long enough (whole words)."""
        words = [re.sub(r"\s+", " ", name).strip()]
        words += [p for p in re.split(r"\s+", name.strip()) if len(p) >= self._min_part]
        self._seed_words.setdefault("PERSON_NAME", []).extend(words)
        self._rebuild()

    def add_seed_account(self, account: str) -> None:
        digits = re.sub(r"\D", "", account)
        forms = [account.strip()] + ([digits] if len(digits) >= MIN_ACCOUNT_DIGITS else [])
        self._seed_words.setdefault("BANK_ACCOUNT", []).extend(forms)
        self._rebuild()

    def _rebuild(self) -> None:
        self._seed_rules = [
            WordListRule(f"SEED-{cat}", cat, "header_seed", "redact", PRIORITY["seed"], words, True)
            for cat, words in self._seed_words.items()
        ]

    def scan(self, text: str, *, force_redact: bool = False) -> ScanResult:
        if not text:
            return ScanResult(text)
        folded = fold(text)
        spans: list[Span] = []
        for rule in self._seed_rules + self._rules:
            spans.extend(rule.find(text, folded))
        # longest span wins, ties by priority then rule id
        # Text that is already a redaction token stays as it is: its hex can look like a phone or account
        # number, and masking it again would stop it matching what was stored before (flaw F-007).
        tokens = [m.span() for m in self._token.finditer(text)]
        spans = [s for s in spans if not any(a <= s.start and s.end <= b for a, b in tokens)]
        chosen: list[Span] = []
        for s in sorted(spans, key=lambda s: (-(s.end - s.start), -s.priority, s.rule_id, s.start)):
            if all(s.end <= c.start or s.start >= c.end for c in chosen):
                chosen.append(s)
        chosen.sort(key=lambda s: s.start)
        findings, out = [], text
        for s in reversed(chosen):
            action = "redact" if force_redact else ("flag" if self._flag_all else s.action)
            token = (
                self._hasher.token(s.category, text[s.start : s.end])
                if action == "redact"
                else None
            )
            if token:
                out = out[: s.start] + token + out[s.end :]
            findings.append(Finding(s.rule_id, s.source, s.category, s.start, s.end, action, token))
        findings.reverse()
        return ScanResult(out, findings)
