"""Project configuration: the optional `keystone.yml` at the root of a customer project."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from ..models import GoldenQuestion
from ._yaml import load_yaml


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
    # Link tables by column names (StoreKey -> Store) when no foreign keys are declared:
    # auto = only if the project declares none (Synapse dedicated pools), always, never.
    link_by_name: Literal["auto", "always", "never"] = "auto"

    @classmethod
    def load(cls, root: Path) -> ProjectConfig:
        for name in ("keystone.yml", "keystone.yaml"):
            path = root / name
            if path.exists():
                data: dict[str, Any] = dict(load_yaml(path) or {})
                return cls.model_validate(data)
        from ..naming import slug
        return cls(domain=slug(root.resolve().name))
