from keystone.catalog import Asset, AssetKind, Catalog, EdgeKind
from keystone.models import Evidence


def _cat():
    c = Catalog()
    c.add_table("db.bronze.raw", "uc", layer="bronze")
    c.add_table("db.gold.dim_x", "dbt", layer="gold", description="X")
    c.add_table("db.silver.dim_x", "dbt", layer="silver")
    c.add_column("db.gold.dim_x", "id", "dbt")
    c.add_column("db.bronze.raw", "id", "uc")
    c.link("table:db.gold.dim_x", "table:db.bronze.raw", EdgeKind.derives_from)
    c.link("column:db.gold.dim_x.id", "column:db.bronze.raw.id", EdgeKind.derives_from)
    c.add(Asset(id="measure:M.count", kind=AssetKind.measure, name="count"), "powerbi")
    c.link("measure:M.count", "column:db.gold.dim_x.id", EdgeKind.uses)
    return c


def test_merge_keeps_first_values_and_unions_sources():
    c = _cat()
    c.add_table("db.gold.dim_x", "uc", description="Other", owner="team", tags=["a"])
    t = c.assets["table:db.gold.dim_x"]
    assert t.description == "X" and t.owner == "team" and t.sources == ["dbt", "uc"]
    assert t.descriptions == {"dbt": "X", "uc": "Other"}


def test_link_dedupes_and_adds_counts():
    c = _cat()
    e1 = c.link("column:a", "column:b", EdgeKind.joins_with, Evidence(source="q"), count=3)
    e2 = c.link("column:a", "column:b", EdgeKind.joins_with, Evidence(source="q"), count=4)
    assert e1 is e2 and e1.properties["count"] == 7 and len(e1.evidence) == 1


def test_resolve_table_prefers_gold():
    c = _cat()
    assert c.resolve_table("dim_x") == "table:db.gold.dim_x"
    assert c.resolve_table("silver.dim_x") == "table:db.silver.dim_x"
    assert c.resolve_table("DB.BRONZE.RAW") == "table:db.bronze.raw"
    assert c.resolve_table("nope") is None


def test_upstream_and_downstream():
    c = _cat()
    up = [n for _, n in c.upstream("measure:M.count")]
    assert up == ["column:db.gold.dim_x.id", "column:db.bronze.raw.id"]
    down = {n for _, n in c.downstream("table:db.bronze.raw")}
    assert {"table:db.gold.dim_x", "column:db.gold.dim_x.id", "measure:M.count"} <= down


def test_save_and_load(tmp_path):
    c = _cat()
    c.save(tmp_path / "c.json")
    loaded = Catalog.load(tmp_path / "c.json")
    assert loaded.assets.keys() == c.assets.keys() and len(loaded.edges) == len(c.edges)
    loaded.link("table:db.gold.dim_x", "table:db.bronze.raw", EdgeKind.derives_from)
    assert len(loaded.edges) == len(c.edges)
