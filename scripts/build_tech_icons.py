"""Build src/keystone/app/static/vendor/tech/: the technology icons of the 3D architecture view.

  python scripts/build_tech_icons.py --azure <dir> --aws <dir> --gcp <dir> [<dir>...] --simple-icons <package dir> <output>

Sources, downloaded by hand from their publishers and unchanged (no crop, no rotation, no recolouring):
- Azure Architecture Icons V25, https://learn.microsoft.com/azure/architecture/icons/ (Microsoft terms of use:
  each icon only represents its Azure service, shown with the service's name)
- AWS Architecture Icons (Icon-package_07312026), https://aws.amazon.com/architecture/icons/ (AWS terms)
- Google Cloud icons (core products, categories), https://cloud.google.com/icons (Google terms)
- Simple Icons 16.39.0 (npm simple-icons), CC0 with per-icon license data; brand SVGs get the brand colour
  the package gives. Brands that asked Simple Icons to remove their logo (dbt, AWS, OpenAI, Microsoft...)
  are not drawn from it: the view shows a lettered tile for them.

Writes <output>/<set>/<slug>.svg and <output>/index.json {key: {label, file, set}}, key "<set>:<slug>".
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path

BRANDS = """databricks snowflake apachespark apachekafka apacheairflow terraform kubernetes helm docker githubactions github
gitlab jenkins googlecloud googlebigquery postgresql mysql mongodb redis elasticsearch grafana prometheus apachehadoop
apacheflink python pandas jupyter mlflow pytorch tensorflow huggingface anthropic claude langchain duckdb clickhouse trino
presto apachesuperset looker qlik metabase airbyte prefect git ansible pulumi vault consul istio argo nginx sqlite neo4j
apachehive apachenifi streamlit fastapi githubcopilot modelcontextprotocol ray scikitlearn numpy polars dask apacheparquet
apachedruid mariadb teradata sap opentelemetry datadog newrelic splunk elastic kibana minio ollama mistralai googlegemini
perplexity qdrant milvus dvc weightsandbiases cloudera talend dataiku okta hashicorp keycloak auth0 snyk trivy checkmarx
dependabot sentry rancher podman apachecassandra couchbase influxdb timescale supabase neon firebase cloudflare
digitalocean bitbucket circleci travisci argo fluxcd cilium envoyproxy traefikproxy apacheairflow linux ubuntu redhat
debian alpinelinux openjdk scala r julia rust go nodedotjs javascript typescript graphql apachecouchdb apachesolr
apachepulsar rabbitmq nats natsdotio apacheavro jira confluence slack sonar""".split()


def slug(text: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", text.lower())).strip("-")


def label(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("-", " ").replace("_", " ")).strip()


def copy(src: Path, out: Path, set_: str, name: str, index: dict, data: str | None = None) -> None:
    key_slug = slug(name)
    if not key_slug or f"{set_}:{key_slug}" in index:
        return
    target = out / set_ / f"{key_slug}.svg"
    target.parent.mkdir(parents=True, exist_ok=True)
    if data is None:
        shutil.copyfile(src, target)
    else:
        target.write_text(data, encoding="utf-8")
    index[f"{set_}:{key_slug}"] = {"label": label(name), "file": f"{set_}/{key_slug}.svg", "set": set_}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--azure", type=Path)
    ap.add_argument("--aws", type=Path)
    ap.add_argument("--gcp", type=Path, nargs="*", default=[])
    ap.add_argument("--simple-icons", type=Path)
    ap.add_argument("output", type=Path)
    a = ap.parse_args()
    out = a.output
    if out.exists():
        shutil.rmtree(out)
    index: dict[str, dict] = {}
    if a.azure:  # 00606-icon-service-Azure-Synapse-Analytics.svg
        for f in sorted(a.azure.rglob("*.svg")):
            name = re.sub(r"^\d+-icon-service-", "", f.stem)
            copy(f, out, "azure", name, index)
    if a.aws:  # Arch_Analytics/64/Arch_Amazon-Athena_64.svg: service icons, one size
        for f in sorted(a.aws.rglob("Arch_*_64.svg")):
            if "/64/" in f.as_posix():
                copy(f, out, "aws", re.sub(r"^Arch_|_64$", "", f.stem), index)
    for root in a.gcp:  # BigQuery/SVG/BigQuery-512-color.svg, or category icons
        for f in sorted(root.rglob("*.svg")):
            name = f.parent.parent.name if f.parent.name.upper() == "SVG" else re.sub(r"-?\d+-color.*$|-512.*$", "", f.stem)
            copy(f, out, "gcp", name, index)
    if a.simple_icons:
        meta = {i["slug"]: i for i in json.loads((a.simple_icons / "data" / "simple-icons.json").read_text(encoding="utf-8"))}
        for s in dict.fromkeys(BRANDS):
            f = a.simple_icons / "icons" / f"{s}.svg"
            if not f.exists() or s not in meta:
                continue
            svg = f.read_text(encoding="utf-8").replace("<svg ", f'<svg fill="#{meta[s]["hex"]}" ', 1)
            copy(f, out, "brand", s, index, svg)
            index[f"brand:{s}"]["label"] = meta[s]["title"]
            if meta[s].get("license"):
                index[f"brand:{s}"]["license"] = meta[s]["license"].get("type")
    (out / "index.json").write_text(json.dumps(dict(sorted(index.items())), indent=0), encoding="utf-8")
    counts = {}
    for v in index.values():
        counts[v["set"]] = counts.get(v["set"], 0) + 1
    print(f"{len(index)} icons: {counts}")


if __name__ == "__main__":
    main()
