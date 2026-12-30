"""Configuration files: YAML, with older TOML files still readable.

The YAML loader is deliberately narrow: only true/false are booleans (so the country code NO stays text), dates
and "1:30" stay text, duplicate keys and anchors/aliases are refused, and no Python objects can be built.
"""
from __future__ import annotations

import re
import tomllib
from pathlib import Path

import yaml


class _Loader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        if self.check_event(yaml.events.AliasEvent):
            raise yaml.YAMLError("aliases are not allowed")
        return super().compose_node(parent, index)


_Loader.yaml_implicit_resolvers = {
    first: [(tag, rx) for tag, rx in found
            if tag.rsplit(":", 1)[1] not in ("bool", "int", "float", "timestamp")]
    for first, found in yaml.SafeLoader.yaml_implicit_resolvers.items()}
_Loader.add_implicit_resolver("tag:yaml.org,2002:bool", re.compile(r"^(?:true|false)$"), list("tf"))
_Loader.add_implicit_resolver("tag:yaml.org,2002:int", re.compile(r"^-?(?:0|[1-9][0-9_]*)$"),
                              list("-0123456789"))
_Loader.add_implicit_resolver("tag:yaml.org,2002:float", re.compile(r"^-?(?:0|[1-9][0-9]*)\.[0-9]+$"),
                              list("-0123456789"))


def _mapping(loader, node, deep=False):
    seen = set()
    for key_node, _ in node.value:
        key = loader.construct_object(key_node, deep=True)
        if key in seen:
            raise yaml.YAMLError("duplicate key")
        seen.add(key)
    return yaml.SafeLoader.construct_mapping(loader, node, deep)


_Loader.add_constructor("tag:yaml.org,2002:map", _mapping)


def find_config(directory: Path, stem: str) -> Path:
    """'<stem>.yaml', or an existing '<stem>.toml'. The YAML name is returned when neither exists."""
    preferred = Path(directory) / f"{stem}.yaml"
    legacy = preferred.with_suffix(".toml")
    return legacy if not preferred.is_file() and legacy.is_file() else preferred


def parse_config(path: Path) -> dict:
    """The file as a mapping. Raises ValueError without quoting file contents."""
    text = path.read_text(encoding="utf-8-sig")
    try:
        if path.suffix.lower() == ".toml":
            return tomllib.loads(text)
        data = yaml.load(text, Loader=_Loader)  # noqa: S506 - _Loader is a restricted SafeLoader
    except (tomllib.TOMLDecodeError, yaml.YAMLError, TypeError):
        raise ValueError("not valid") from None
    if not isinstance(data, dict):
        raise ValueError("not a mapping")
    return data


def toml_to_yaml(source: Path, target: Path, replace: dict | None = None) -> Path:
    """Write a TOML file as YAML (comments are not carried over). Never overwrites."""
    if target.exists():
        raise FileExistsError(target.name)
    data = parse_config(source)
    data.update(replace or {})
    target.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    target.chmod(0o600)
    return target
