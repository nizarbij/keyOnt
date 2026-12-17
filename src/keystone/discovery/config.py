"""Project configuration: the optional `keystone.yml` at the root of a customer project."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from ..models import GoldenQuestion
from . import layouts as _layouts
from ._yaml import load_yaml
from .layouts import Layout


class ProjectConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    domain: str = "default"
    owner: str | None = None
    description: str | None = None
    catalog: str | None = None
    platform: str = "databricks"
    semantic_schema: str = "semantic"
    synonyms: dict[str, str] = {}
    pii_columns: list[str] = []
    exclude: list[str] = ["target", "dbt_packages", "node_modules", ".git", ".venv"]
    golden_questions: list[GoldenQuestion] = []
    min_join_count: int = 5
    exclude_tables: list[str] = []          # regexes on table names never turned into concepts
    # The project's own file layouts mapped onto Keystone fields (keystone.layouts.yml; see layouts.py).
    layouts: dict[str, Layout] = {}
    # Link tables by column names (StoreKey -> Store) when no foreign keys are declared:
    # auto = only if the project declares none (Synapse dedicated pools), always, never.
    link_by_name: Literal["auto", "always", "never"] = "auto"

    @classmethod
    def load(cls, root: Path) -> ProjectConfig:
        config = None
        for name in ("keystone.yml", "keystone.yaml"):
            path = root / name
            if path.exists():
                data: dict[str, Any] = dict(load_yaml(path) or {})
                config = cls.model_validate(data)
                break
        if config is None:
            from ..naming import slug
            config = cls(domain=slug(root.resolve().name))
        config.layouts = {**_layouts.load(root), **config.layouts}  # keystone.yml wins over the agent's file
        return config
