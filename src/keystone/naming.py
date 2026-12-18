"""Naming rules shared by discovery and inference: slugs, concept names, metric ids, layers."""
from __future__ import annotations

import re
import unicodedata

DEFAULT_PREFIXES = (
    "dim_", "fct_", "fact_", "stg_", "int_", "vw_", "raw_", "src_", "tbl_",
    "bronze_", "silver_", "gold_", "crm_", "core_", "erp_", "slv_", "brz_", "gld_", "lnd_",
)
DEFAULT_SUFFIXES = (
    "_monthly", "_daily", "_weekly", "_master", "_snapshot", "_history", "_hist",
    "_current", "_latest", "_scd2", "_scd", "_dim", "_fact",
)
DEFAULT_SYNONYMS = {
    "client": "customer", "cust": "customer", "acct": "account",
    "txn": "transaction", "trx": "transaction", "prod": "product",
}
# Suffixes that make a table a time series of an entity (grain = key + period).
TEMPORAL_SUFFIXES = ("_monthly", "_daily", "_weekly", "_snapshot", "_history", "_hist", "_scd2", "_scd")

_LAYER_WORDS = {
    "bronze": "bronze", "raw": "bronze", "landing": "bronze", "source": "bronze", "sources": "bronze",
    "silver": "silver", "staging": "silver", "intermediate": "silver", "conformed": "silver",
    "gold": "gold", "marts": "gold", "mart": "gold", "semantic": "gold", "presentation": "gold",
}
_LAYER_PREFIXES = {"raw_": "bronze", "src_": "bronze", "brz_": "bronze", "stg_": "silver", "int_": "silver", "slv_": "silver",
                   "dim_": "gold", "fct_": "gold", "fact_": "gold"}
LAYER_RANK = {"gold": 0, "silver": 1, "bronze": 2, None: 3}


def slug(text: str) -> str:
    """'Active Clients' -> 'active_clients'; 'Delinquency 30+' -> 'delinquency_30_plus'."""
    text = text.replace("+", " plus ").replace("%", " pct ").replace("#", " num ")
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", text)
    text = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", text)  # acronyms: ITMachine -> IT_Machine
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def fold(text: str) -> str:
    """Lowercase without accents: 'Région' -> 'region', 'Prêt' -> 'pret'."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


def tokens(text: str) -> list[str]:
    """Lowercase, accent-free word tokens, '+' and punctuation dropped. Used for matching questions."""
    return re.findall(r"[a-z0-9]+", fold(text).replace("%", " pct "))


_INVARIANT = {"series", "species", "news", "status", "analysis", "basis", "data", "metadata"}


def singular(word: str) -> str:
    if len(word) <= 3 or word in _INVARIANT or word.endswith(("ss", "us", "is")):
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith(("ches", "shes", "xes", "zes", "sses")):
        return word[:-2]
    if word.endswith("s"):
        return word[:-1]
    return word


def pascal(snake: str) -> str:
    return "".join(p[:1].upper() + p[1:] for p in snake.split("_") if p)


def words(name: str) -> str:
    """'LoanApplication' -> 'Loan application'."""
    spaced = re.sub(r"(?<!^)(?=[A-Z])", " ", name).lower()
    return spaced[:1].upper() + spaced[1:]


def strip_affixes(name: str, prefixes=DEFAULT_PREFIXES, suffixes=DEFAULT_SUFFIXES) -> str:
    base = name.lower()
    changed = True
    while changed:
        changed = False
        for p in prefixes:
            if base.startswith(p) and len(base) > len(p):
                base, changed = base[len(p):], True
        for s in suffixes:
            if base.endswith(s) and len(base) > len(s):
                base, changed = base[: -len(s)], True
    return base


def apply_synonyms(parts: list[str], synonyms: dict[str, str]) -> list[str]:
    out = []
    for p in parts:
        stem = singular(p)
        if stem in synonyms:
            mapped = synonyms[stem]
            out.append(mapped + "s" if stem != p and not mapped.endswith("s") else mapped)
        else:
            out.append(p)
    return out


def concept_base(table_name: str, synonyms: dict[str, str] | None = None,
                 prefixes=DEFAULT_PREFIXES, suffixes=DEFAULT_SUFFIXES) -> str:
    """'core_client_master' -> 'customer' (snake case, singular, synonyms applied)."""
    syn = DEFAULT_SYNONYMS | (synonyms or {})
    name = table_name.split(".")[-1]
    # Power BI names imported tables 'schema table' (dw Dim_Products); a business name has no '_'.
    if (m := re.fullmatch(r"[A-Za-z]\w*\s+(\w+)", name.strip())) and "_" in m.group(1):
        name = m.group(1)
    # slug first so CamelCase names keep their words: DimAccount -> dim_account -> account
    parts = strip_affixes(slug(name), prefixes, suffixes).split("_")
    parts = [p for p in parts if p]
    if not parts:
        return ""
    parts[-1] = singular(parts[-1])
    return "_".join(apply_synonyms(parts, syn))


def concept_name(table_name: str, synonyms: dict[str, str] | None = None) -> str:
    return pascal(concept_base(table_name, synonyms))


def metric_id(name: str, synonyms: dict[str, str] | None = None) -> str:
    """'Active Clients' and 'Active Customers' both -> 'active_customers'."""
    syn = DEFAULT_SYNONYMS | (synonyms or {})
    return "_".join(apply_synonyms(slug(name).split("_"), syn))


def infer_layer(path_parts: list[str] | tuple[str, ...] = (), schema: str | None = None,
                name: str | None = None) -> str | None:
    """Medallion layer from schema name, folder names, then table prefix."""
    for candidate in [schema or "", *reversed([p.lower() for p in path_parts])]:
        for word in re.split(r"[^a-z]+", candidate.lower()):
            if word in _LAYER_WORDS:
                return _LAYER_WORDS[word]
    if name:
        for prefix, layer in _LAYER_PREFIXES.items():
            if name.lower().startswith(prefix):
                return layer
    return None
