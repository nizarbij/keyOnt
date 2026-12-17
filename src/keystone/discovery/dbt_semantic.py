"""dbt Semantic Layer (MetricFlow) reader: entities, dimensions and metrics.

Both YAML specs are read:
- current: `entity:` / `dimension:` on model columns, `metrics:` on a model and at top level;
- legacy: top-level `semantic_models:` (entities, dimensions, measures) and `metrics:` with
  `type_params`.
Simple, ratio and derived metrics compile to SQL over their model's table. Cumulative and
conversion metrics, and derived metrics with time offsets, keep `language: metricflow`.
Foreign entities become foreign-key references to the model where the entity is primary.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..catalog import Asset, AssetKind, Catalog, EdgeKind, column_id, table_id
from ..models import Evidence
from ._yaml import line_of

SOURCE = "dbt"
_AGG = {"sum": "SUM({})", "count": "COUNT({})", "count_distinct": "COUNT(DISTINCT {})", "average": "AVG({})",
        "avg": "AVG({})", "min": "MIN({})", "max": "MAX({})", "median": "MEDIAN({})"}
_JINJA = re.compile(r"\{\{\s*(Dimension|TimeDimension|Entity)\(\s*['\"]([^'\"]+)['\"][^)]*\)[^}]*\}\}")
_REF = re.compile(r"""ref\(\s*['"]([^'"]+)['"]\s*\)""")


class Untranslatable(ValueError):
    pass


@dataclass
class _Model:
    fqn: str
    entities: dict[str, tuple[str, str]] = field(default_factory=dict)  # name -> (type, column)
    dimensions: dict[str, str] = field(default_factory=dict)            # name -> column expression


@dataclass
class _Metric:
    name: str
    spec: dict
    model: str | None
    path: str
    simple: tuple[str, str] | None = None  # (agg, expr) for simple metrics and legacy measures


def read_semantic(yml_files: list[tuple[Path, Path, dict]], fqns: dict[str, str], catalog: Catalog,
                  rel: Callable[[Path], str]) -> int:
    """Returns the number of metrics read."""
    models: dict[str, _Model] = {}
    metrics: dict[str, _Metric] = {}
    measures: dict[str, tuple[str, str, str]] = {}  # legacy measure -> (model fqn, agg, expr)

    for _, yml, data in yml_files:
        for spec in data.get("models") or []:
            if spec.get("name") not in fqns:
                continue
            m = models.setdefault(spec["name"], _Model(fqns[spec["name"]]))
            for col in spec.get("columns") or []:
                ent, dim = col.get("entity"), col.get("dimension")
                if isinstance(ent, dict):
                    m.entities[ent.get("name") or col["name"]] = (ent.get("type", ""), col["name"])
                    _mark(catalog, m.fqn, col["name"], entity_type=ent.get("type"), entity_name=ent.get("name"))
                if isinstance(dim, dict) or dim is True:
                    dim = dim if isinstance(dim, dict) else {}
                    m.dimensions[dim.get("name") or col["name"]] = col["name"]
                    _mark(catalog, m.fqn, col["name"], dimension_type=dim.get("type"))
            for met in spec.get("metrics") or []:
                metrics[met["name"]] = _Metric(met["name"], met, spec["name"], rel(yml),
                                               (met.get("agg", "sum"), str(met.get("expr") or met["name"])))
        for sm in data.get("semantic_models") or []:
            ref = _REF.search(str(sm.get("model", "")))
            if not ref or ref.group(1) not in fqns:
                continue
            m = models.setdefault(ref.group(1), _Model(fqns[ref.group(1)]))
            for ent in sm.get("entities") or []:
                column = str(ent.get("expr") or ent["name"])
                m.entities[ent["name"]] = (ent.get("type", ""), column)
                _mark(catalog, m.fqn, column, entity_type=ent.get("type"), entity_name=ent["name"])
            for dim in sm.get("dimensions") or []:
                m.dimensions[dim["name"]] = str(dim.get("expr") or dim["name"])
            for mea in sm.get("measures") or []:
                measures[mea["name"]] = (m.fqn, mea.get("agg", "sum"), str(mea.get("expr") or mea["name"]))
        for met in data.get("metrics") or []:
            if isinstance(met, dict) and met.get("name"):
                metrics.setdefault(met["name"], _Metric(met["name"], met, None, rel(yml)))

    by_fqn = {m.fqn: m for m in models.values()}
    cache: dict[str, tuple[str, str]] = {}

    def resolve_filter(text: str, model: _Model) -> str:
        def sub(match: re.Match) -> str:
            kind, ref = match.group(1), match.group(2)
            if kind == "TimeDimension":
                raise Untranslatable("time-dimension filter")
            name = ref.split("__")[-1]
            if kind == "Entity":
                return model.entities.get(name, ("", name))[1]
            return model.dimensions.get(name, name)
        return _JINJA.sub(sub, text).strip()

    def compile_metric(name: str, stack: tuple[str, ...] = ()) -> tuple[str, str]:
        """(sql, model fqn) of a metric, or Untranslatable."""
        if name in cache:
            return cache[name]
        if name in stack or name not in metrics and name not in measures:
            raise Untranslatable(f"unknown metric {name}")
        if name not in metrics:  # a legacy measure used directly
            fqn_, agg, expr = measures[name]
            return _agg(agg, expr, None), fqn_
        met = metrics[name]
        spec, params = met.spec, met.spec.get("type_params") or {}
        kind = spec.get("type", "simple")
        if kind == "simple":
            measure = params.get("measure")
            if measure:
                mname = measure if isinstance(measure, str) else measure.get("name")
                if mname not in measures:
                    raise Untranslatable(f"unknown measure {mname}")
                fqn_, agg, expr = measures[mname]
                filt = spec.get("filter") or (measure.get("filter") if isinstance(measure, dict) else None)
            elif met.simple and met.model:
                fqn_, (agg, expr), filt = fqns[met.model], met.simple, spec.get("filter")
            else:
                raise Untranslatable("simple metric without measure or model")
            model = by_fqn.get(fqn_, _Model(fqn_))
            cond = resolve_filter(_one_filter(filt), model) if filt else None
            out = (_agg(agg, expr, cond), fqn_)
        elif kind == "ratio":
            num = params.get("numerator") or spec.get("numerator")
            den = params.get("denominator") or spec.get("denominator")
            (n_sql, n_m), (d_sql, d_m) = (compile_metric(_name(num), (*stack, name)),
                                          compile_metric(_name(den), (*stack, name)))
            if n_m != d_m or _filter_of(num) or _filter_of(den):
                raise Untranslatable("ratio across two models or with filters")
            out = (f"{n_sql} / NULLIF({d_sql}, 0)", n_m)
        elif kind == "derived":
            expr = str(params.get("expr") or spec.get("expr") or "")
            inputs = params.get("metrics") or spec.get("input_metrics") or []
            model_of: set[str] = set()
            for inp in inputs:
                inp = {"name": inp} if isinstance(inp, str) else inp
                if inp.get("offset_window") or inp.get("offset_to_grain") or inp.get("filter"):
                    raise Untranslatable("derived metric with a time offset or filter")
                sql, mod = compile_metric(inp["name"], (*stack, name))
                model_of.add(mod)
                expr = re.sub(rf"\b{re.escape(inp.get('alias') or inp['name'])}\b", f"({sql})", expr)
            if len(model_of) != 1:
                raise Untranslatable("derived metric across models")
            out = (expr, model_of.pop())
        else:
            raise Untranslatable(f"{kind} metric")
        cache[name] = out
        return out

    for name, met in metrics.items():
        try:
            sql, model_fqn, language = *compile_metric(name), "sql"
        except Untranslatable as exc:
            sql, language = json.dumps({k: v for k, v in met.spec.items() if k not in ("label", "description")},
                                       default=str), "metricflow"
            model_fqn = fqns.get(met.model or "") or _first_model(met, metrics, measures, fqns)
            met.spec.setdefault("_why", str(exc))
        mid = f"measure:dbt.{name}"
        catalog.add(Asset(
            id=mid, kind=AssetKind.measure, name=name, description=met.spec.get("description"),
            properties={k: v for k, v in {
                "expression": sql, "language": language, "table": model_fqn, "model": "dbt",
                "label": met.spec.get("label"), "source_kind": "dbt metric",
                "untranslated_reason": met.spec.get("_why")}.items() if v},
            evidence=[Evidence(source=met.path, line=line_of(met.spec), detail=f"dbt metric {name}")]), SOURCE)
        if model_fqn:
            catalog.link(mid, table_id(model_fqn), EdgeKind.uses)

    # Foreign entities point at the model where the same entity is primary.
    primary = {name: (m.fqn, col) for m in models.values() for name, (typ, col) in m.entities.items()
               if typ in ("primary", "unique", "natural")}
    for m in models.values():
        for name, (typ, col) in m.entities.items():
            if typ == "foreign" and name in primary and primary[name][0] != m.fqn:
                target_fqn, target_col = primary[name]
                catalog.add_column(target_fqn, target_col, SOURCE)
                catalog.link(catalog.add_column(m.fqn, col, SOURCE).id, column_id(target_fqn, target_col),
                             EdgeKind.references, Evidence(source=m.fqn, detail=f"dbt semantic entity {name}"))
    return len(metrics)


def _mark(catalog: Catalog, fqn_: str, column: str, **props: Any) -> None:
    catalog.add_column(fqn_, column, SOURCE, properties={k: v for k, v in props.items() if v})


def _agg(agg: str, expr: str, cond: str | None) -> str:
    agg = agg.lower()
    if agg == "sum_boolean":
        test = f"{cond} AND {expr}" if cond else expr
        return f"SUM(CASE WHEN {test} THEN 1 ELSE 0 END)"
    if agg not in _AGG:
        raise Untranslatable(f"aggregation {agg}")
    return _AGG[agg].format(f"CASE WHEN {cond} THEN {expr} END" if cond else expr)


def _one_filter(filt: Any) -> str:
    if isinstance(filt, list):
        return " AND ".join(f"({f.strip()})" for f in filt)
    return str(filt)


def _name(ref: Any) -> str:
    return ref if isinstance(ref, str) else ref.get("name", "")


def _filter_of(ref: Any) -> Any:
    return None if isinstance(ref, str) else ref.get("filter")


def _first_model(met: _Metric, metrics: dict, measures: dict, fqns: dict) -> str | None:
    params = met.spec.get("type_params") or {}
    for ref in [params.get("measure"), params.get("numerator"), met.spec.get("numerator"),
                met.spec.get("input_metric"), params.get("metric"), met.spec.get("base_metric"),
                *(params.get("metrics") or []), *(met.spec.get("input_metrics") or [])]:
        name = _name(ref) if ref else None
        if name in measures:
            return measures[name][0]
        if name in metrics and metrics[name].model:
            return fqns.get(metrics[name].model)
    return None
