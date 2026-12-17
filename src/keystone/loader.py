"""Load, validate and dump Keystone YAML."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from .models import Ontology

HEADER = "# Keystone ontology. Drafted by `keystone discover`; review before certifying.\n"


class _Loader(yaml.SafeLoader):
    """YAML 1.2 booleans: only true/false. In YAML 1.1 `on: Account` would load as {True: ...}."""


_Loader.yaml_implicit_resolvers = {
    k: [(tag, rx) for tag, rx in v if tag != "tag:yaml.org,2002:bool"]
    for k, v in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_Loader.add_implicit_resolver("tag:yaml.org,2002:bool", re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"),
                              list("tTfF"))


def loads(text: str) -> Ontology:
    return Ontology.model_validate(yaml.load(text, Loader=_Loader) or {})


def load(path: str | Path) -> Ontology:
    return loads(Path(path).read_text(encoding="utf-8"))


_LAST = ("status", "confidence", "evidence")


def _governed_last(item: dict[str, Any]) -> dict[str, Any]:
    """Show what an item is first, and its review state (always including status) last."""
    item.setdefault("status", "draft")
    return {**{k: v for k, v in item.items() if k not in _LAST}, **{k: item[k] for k in _LAST if k in item}}


def to_data(ontology: Ontology) -> dict[str, Any]:
    data = ontology.model_dump(mode="json", by_alias=True, exclude_none=True, exclude_defaults=True)
    for key in ("concepts", "metrics", "rules", "actions"):
        if key in data:
            data[key] = {name: _governed_last(v) for name, v in data[key].items()}
    for key in ("relationships", "constraints", "faq"):
        if key in data:
            data[key] = [_governed_last(v) for v in data[key]]
    for concept in data.get("concepts", {}).values():
        for prop in concept.get("properties", {}).values():
            prop.setdefault("type", "string")
            prop.update({k: prop.pop(k) for k in list(prop) if k != "type"})
    return data


def dumps(ontology: Ontology, header: str = "") -> str:
    return header + yaml.dump(to_data(ontology), Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=110)


def save(ontology: Ontology, path: str | Path, header: str = HEADER) -> None:
    Path(path).write_text(dumps(ontology, header), encoding="utf-8")


class _Dumper(yaml.SafeDumper):
    """Short lists and small flat maps on one line, like the hand-written examples."""


def _scalar(v: Any) -> bool:
    return isinstance(v, (str, int, float, bool)) or v is None


def _represent_list(dumper: yaml.SafeDumper, data: list):
    flow = all(_scalar(v) for v in data) and sum(len(str(v)) for v in data) < 80
    return dumper.represent_sequence("tag:yaml.org,2002:seq", data, flow_style=flow)


def _represent_dict(dumper: yaml.SafeDumper, data: dict):
    flat = all(_scalar(v) or (isinstance(v, list) and all(_scalar(x) for x in v)) for v in data.values())
    flow = flat and len(data) <= 4 and sum(len(str(k)) + len(str(v)) for k, v in data.items()) < 70
    return dumper.represent_mapping("tag:yaml.org,2002:map", data, flow_style=flow)


def _represent_str(dumper: yaml.SafeDumper, data: str):
    style = "|" if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


_Dumper.add_representer(list, _represent_list)
_Dumper.add_representer(dict, _represent_dict)
_Dumper.add_representer(str, _represent_str)
