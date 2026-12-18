"""The platform the data runs on, read from the repository: CI/CD pipelines, infrastructure as code,
Kubernetes and containers.

- CI/CD: GitHub Actions, Azure DevOps, GitLab CI, Jenkins. What triggers them, their jobs, the tools
  they run (Terraform, kubectl, Helm, dbt, Databricks, SQL...) and the files they deploy.
- Infrastructure as code: Terraform resources and modules, Bicep resources and modules, ARM templates.
- Kubernetes: manifests (workloads, services, ingresses, network policies, RBAC), Helm charts.
- Containers: Dockerfiles and Docker Compose services.
- Databricks Asset Bundles: jobs, their tasks and clusters (with the cluster's security mode), pipelines,
  targets and permissions.
- Access: Azure role assignments (Terraform and Bicep), Databricks grants and permissions, Key Vault
  access policies, read into the same shape as SQL grants (see `access`).

Only names, types and how things connect are kept. Attribute values (passwords, connection strings,
secret data) are never read into the catalog. Each asset gets a category: cicd, compute, kubernetes,
network, security, data, observability or other.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

import yaml

from ..catalog import Asset, AssetKind, Catalog, EdgeKind
from ..models import Evidence
from . import access, hcl

SOURCE = "platform"
CATEGORIES = ("cicd", "compute", "kubernetes", "network", "security", "data", "observability", "other")
_SKIP_DIRS = {".git", ".terraform", "node_modules", ".venv", "__pycache__", "target", "dbt_packages"}

# Resource type -> category, first match wins: security before network (a firewall is both).
_CATEGORY_RULES = [
    ("cicd", r"^azuredevops_|^github_(?:actions|repository|branch|team)|^gitlab_|devops"),
    ("security", r"^databricks_(?:group|user|service_principal|grants?|permissions|secret|token|ip_access)|"
                 r"^snowflake_(?:grant|account_role|database_role|user|service_user|legacy_service_user|network_policy|"
                 r"masking_policy|row_access_policy|authentication_policy)|key_?vault|firewall|network_security|security_group|\bnsg|waf|security_?center|defender|sentinel|"
                 r"ddos|bastion|policy|certificate|secret|endpoint_?protection|antimalware|crowdstrike|sentinelone|"
                 r"role_?assignment|role_?definition|managed_?identity|user_assigned_identity|identit|\biam|azuread|"
                 r"entra|kms|service_?account|administrators|access_?polic|microsoft\.authorization|microsoft\.security|microsoft\.managedidentity|private_?link_scope"),
    ("kubernetes", r"kubernetes|\baks|\beks|\bgke|container_cluster|managedclusters|openshift"),
    ("observability", r"log_?analytics|application_?insights|app_?insights|monitor|alert|action_?group|dashboard|"
                      r"diagnostic|workbook|microsoft\.insights|operationalinsights|prometheus|grafana|cloudwatch|"
                      r"logging|metric_"),
    ("data", r"storage|data_?lake|adls|sql|database|cosmos|documentdb|synapse|databricks|data_?factory|fabric|"
             r"eventhub|event_hub|kafka|redis|bigquery|s3_bucket|purview|postgres|mysql|mariadb|snowflake|lakehouse|"
             r"warehouse|dataset|glue|redshift|dynamodb|search_service|cognitive|machinelearning|microsoft\.storage|"
             r"microsoft\.sql|microsoft\.datafactory|microsoft\.databricks|microsoft\.synapse|microsoft\.dbfor"),
    ("network", r"network|vnet|subnet|private_?endpoint|private_?dns|dns|load_?balancer|application_?gateway|"
                r"front_?door|public_?ip|\bnat|route|vpn|peering|cdn|api_?management|apim|microsoft\.network"),
    ("compute", r"virtual_?machine|\bvm|scale_?set|vmss|instance|app_?service|service_?plan|web_?app|function|"
                r"container_?app|container_?group|container_?registry|batch|microsoft\.compute|microsoft\.web|"
                r"microsoft\.containerregistry|microsoft\.app|ec2|lambda|cloud_?run|app_?engine|serverfarms|sites"),
]
_K8S_KINDS = {
    "kubernetes": {"deployment", "statefulset", "daemonset", "job", "cronjob", "pod", "replicaset", "namespace",
                   "configmap", "persistentvolumeclaim", "persistentvolume", "horizontalpodautoscaler",
                   "poddisruptionbudget", "storageclass"},
    "network": {"service", "ingress", "gateway", "httproute", "virtualservice", "destinationrule", "serviceentry",
                "ingressclass", "endpoints"},
    "security": {"networkpolicy", "authorizationpolicy", "peerauthentication", "requestauthentication",
                 "podsecuritypolicy", "secret", "role", "rolebinding", "clusterrole", "clusterrolebinding",
                 "serviceaccount", "certificate", "issuer", "clusterissuer", "sealedsecret", "externalsecret"},
    "observability": {"servicemonitor", "podmonitor", "prometheusrule"},
}
_WORKLOADS = {"deployment", "statefulset", "daemonset", "job", "cronjob", "pod", "replicaset"}
_IMAGE_CATEGORY = [("data", r"postgres|mysql|mariadb|mssql|sqlserver|azure-sql-edge|redis|mongo|kafka|zookeeper|"
                            r"elasticsearch|opensearch|minio|cassandra|clickhouse|spark|airflow|trino|neo4j"),
                   ("observability", r"grafana|prometheus|loki|jaeger|otel|opentelemetry|zipkin|kibana"),
                   ("network", r"nginx|traefik|envoy|haproxy|caddy|istio"),
                   ("security", r"vault|keycloak|oauth2-proxy")]
# Tools a pipeline runs, read from its text, and the part of the architecture each one deploys.
TOOLS = [
    ("Terraform", r"\bterraform\b|terraformtask|tfplan"),
    ("Bicep / ARM", r"\.bicep\b|az deployment|azureresourcemanagertemplatedeployment|azure/arm-deploy|new-azresourcegroupdeployment"),
    ("Kubernetes", r"\bkubectl\b|\bkustomize\b|\bskaffold\b|kubernetesmanifest|k8s-deploy|azure/aks-set-context"),
    ("Helm", r"\bhelm\b|helmdeploy"),
    ("Docker", r"docker build|docker push|docker/build-push-action|docker@\d|\bbuildah\b|\bkaniko\b|containerregistry|acr build"),
    ("dbt", r"\bdbt (?:run|build|test|seed|deps|compile|docs)\b|dbt-core|dbt-"),
    ("Databricks", r"databricks"),
    ("Data Factory", r"datafactory|data factory|\badf\b|adfpublish|@microsoft/azure-data-factory-utilities"),
    ("SQL", r"sqlpackage|dacpac|sqlcmd|sqlazuredacpacdeployment|flyway|liquibase|sqlproj|invoke-sqlcmd"),
    ("Fabric", r"\bfabric\b|fabric-cicd|fabric_cicd|powerbi\.com/v1\.0/myorg/groups"),
    ("Power BI", r"powerbi|power bi|\.pbix|\.pbip|tabular editor"),
    ("Python", r"\bpytest\b|\bpip install\b|\bpoetry\b|\buv (?:sync|run)\b|setup\.py|\btox\b"),
    ("Security scan", r"codeql|\btrivy\b|\bsnyk\b|sonar|checkov|tfsec|gitleaks|\bgrype\b|defender|dependency-check|"
                      r"\bbandit\b|semgrep|credscan|microsoft-security-devops"),
    ("Azure", r"azure/login|azurecli@|azurepowershell@|\baz (?:login|account|group|resource)\b"),
    ("AWS", r"aws-actions|\baws (?:s3|ecr|eks|cloudformation|sts)\b"),
    ("Google Cloud", r"google-github-actions|\bgcloud\b"),
]
TOOL_TARGET = {"Terraform": "platform", "Bicep / ARM": "platform", "Kubernetes": "platform", "Helm": "platform",
               "Docker": "platform", "Security scan": "platform", "Azure": "platform", "AWS": "platform",
               "Google Cloud": "platform", "dbt": "data", "Databricks": "data", "Data Factory": "data",
               "SQL": "data", "Fabric": "data", "Python": "data", "Power BI": "semantic"}
# Built-in Azure roles by id, when a template gives the id rather than the name.
AZURE_ROLES = {"8e3af657-a8ff-443c-a75c-2fe8c4bcb635": "Owner", "b24988ac-6180-42a0-ab88-20f7382dd24c": "Contributor",
               "acdd72a7-3385-48ef-bd42-f606fba81ae7": "Reader",
               "ba92f5b4-2d11-453d-a403-e96b0029c9fe": "Storage Blob Data Contributor",
               "2a2b9908-6ea1-4ae2-8e65-a410df84e7d1": "Storage Blob Data Reader",
               "b7e6dc6d-f1e8-4753-8033-0f276bb0955b": "Storage Blob Data Owner",
               "4633458b-17de-408a-b874-0445c86b69e6": "Key Vault Secrets User",
               "00482a5a-887f-4fb3-b363-3b7fe8e74483": "Key Vault Administrator",
               "18d7d88d-d35e-4fb5-a5c3-7773c20a72d9": "User Access Administrator"}
_UC_TARGETS = ("catalog", "schema", "table", "view", "external_location", "storage_credential", "metastore", "volume",
               "function", "model", "share")
_PERMISSION_TARGETS = ("cluster_id", "job_id", "pipeline_id", "sql_endpoint_id", "warehouse_id", "notebook_path",
                       "directory_path", "cluster_policy_id", "instance_pool_id", "repo_id", "serving_endpoint_id",
                       "experiment_id", "registered_model_id", "authorization", "dashboard_id", "workspace_file_path")
# A pipeline that runs none of these only checks the code (fmt, validate, lint, test): it validates.
_DEPLOY_VERBS = re.compile(r"terraform\s+(?:-\S+\s+)*(?:apply|destroy|import)|kubectl\s+(?:apply|create|replace|rollout)|"
                           r"helm\s+(?:install|upgrade)|skaffold\s+(?:run|deploy)|az\s+deployment|bicep|"
                           r"azureresourcemanagertemplatedeployment|azure/arm-deploy|databricks\s+bundle\s+(?:deploy|run)|"
                           r"databricks\s+(?:workspace\s+import|jobs\s+(?:create|reset|run-now))|docker\s+push|"
                           r"build-push-action|sqlpackage|dacpac|sqlazuredacpacdeployment|flyway\s+migrate|liquibase\s+update|"
                           r"\bdbt\s+(?:run|build|seed)|fabric-cicd|publish_all_items|deploy|release", re.I)
_GENERIC = {"this", "main", "default", "example", "primary", "resource", "res", "module", "app"}
# Folders and files named after a deployment flag: terraform -chdir=infra, kubectl apply -f k8s/, cd infra...
_FLAG_PATH = re.compile(r"""(?:-chdir=|working-?directory:\s*|(?:\s-f|--filename|--file|-k|--kustomize|--template-file|"""
                        r"""\bcd|\bpushd)\s+|(?:templateFile|csmFile|templateLocation|manifests|chartPath):\s*)['"]?([\w./-]+)""", re.I)
_PATHISH = re.compile(r"(?<![\w$])((?:\.{1,2}/)?[\w.-]+(?:/[\w.-]+)+/?|[\w.-]+\.(?:bicep|tf|ya?ml|json|sql|dacpac))")


def category_of(rtype: str) -> str:
    low = rtype.lower()
    for cat, pattern in _CATEGORY_RULES:
        if re.search(pattern.replace(r"\b", "(?<![a-z0-9])"), low):
            return cat
    return "other"


def platform_id(*parts: str) -> str:
    return "platform:" + "/".join(p.strip("/").lower() for p in parts if p)


def _files(root: Path, exclude: Iterable[str]) -> list[Path]:
    skip = _SKIP_DIRS | set(exclude)
    return sorted(p for p in root.rglob("*") if p.is_file()
                  and not any(part in skip for part in p.relative_to(root).parts[:-1]))


def _blocks(text: str, start: int) -> int:
    """The index just after the brace block opening at or after `start` (strings are skipped)."""
    i, depth, quote = text.index("{", start), 0, None
    while i < len(text):
        c = text[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = None
        elif c in "\"'":
            quote = c
        elif c == "#" or text.startswith("//", i):
            nl = text.find("\n", i)
            i = len(text) if nl < 0 else nl
            continue
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return len(text)


def _line(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


class _Reader:
    def __init__(self, root: Path, catalog: Catalog):
        self.root, self.catalog = root, catalog
        self.claimed: set[str] = set()   # files read here, never sampled as business layouts
        self.by_file: dict[str, list[str]] = {}  # file -> platform asset ids it defines
        self.pipelines: list[tuple[str, str, str]] = []  # (asset id, file, text) to link once all is read
        self.counts: Counter = Counter()
        self.seen: set[str] = set()
        self.refs: list[tuple[str, str, str, dict[str, Any]]] = []  # data pipeline items, linked by name
        self.k8s: list[tuple[str, str, str, dict[str, Any], dict[str, Any], dict[str, Any]]] = []

    def rel(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def add(self, aid: str, name: str, rel: str, line: int | None, technology: str, rtype: str, category: str,
            detail: str | None = None, **properties: Any) -> Asset:
        props = {"category": category, "technology": technology, "type": rtype, "file": rel,
                 **{k: v for k, v in properties.items() if v not in (None, [], {}, "")}}
        asset = self.catalog.add(Asset(id=aid, kind=AssetKind.platform, name=name, properties=props,
                                       evidence=[Evidence(source=rel, line=line, detail=detail or f"{technology} {rtype}")]),
                                 SOURCE)
        self.claimed.add(rel)
        ids = self.by_file.setdefault(rel, [])
        if aid not in ids:
            ids.append(aid)
        if aid not in self.seen:
            self.seen.add(aid)
            self.counts[technology] += 1
        return asset

    def link(self, src: str, dst: str, kind: EdgeKind, rel: str, line: int | None, detail: str, **props: Any) -> None:
        if src != dst and src in self.catalog.assets and dst in self.catalog.assets:
            self.catalog.link(src, dst, kind, Evidence(source=rel, line=line, detail=detail), **props)

    # --- Terraform ------------------------------------------------------------------------------

    def terraform(self, files: list[Path]) -> None:
        scope: dict[str, dict[str, str]] = {}  # directory -> "type.name" / "module.name" -> asset id
        bodies: list[tuple[str, str, str, int, str]] = []
        texts: dict[str, list[str]] = {}  # directory -> its files, for locals and resource names
        for path in files:
            text, rel = path.read_text(encoding="utf-8", errors="replace"), self.rel(path)
            folder = path.parent.relative_to(self.root).as_posix()
            folder = "" if folder == "." else folder
            texts.setdefault(folder, []).append(text)
            for m in re.finditer(r'^\s*(resource|module)\s+"([^"]+)"(?:\s+"([^"]+)")?\s*\{', text, re.M):
                end = _blocks(text, m.start())
                body = text[m.end(): end]
                if m.group(1) == "module":
                    local, rtype = m.group(2), "module"
                    src = re.search(r'^\s*source\s*=\s*"([^"]+)"', body, re.M)
                    source = src.group(1) if src else None
                    aid = platform_id("tf", folder, f"module.{local}")
                    target = (path.parent / source).resolve() if source and source.startswith(".") else None
                    category = self._module_category(target) if target else "other"
                    self.add(aid, local, rel, _line(text, m.start()), "Terraform", "module", category,
                             source=source, folder=folder or ".")
                    scope.setdefault(folder, {})[f"module.{local}"] = aid
                    if target and target.is_dir():
                        try:
                            mod_folder = target.relative_to(self.root).as_posix()
                        except ValueError:
                            mod_folder = None
                        if mod_folder:
                            bodies.append((aid, f"@module:{mod_folder}", rel, _line(text, m.start()), ""))
                else:
                    rtype, local = m.group(2), m.group(3) or ""
                    if re.match(r"(random|null|time|tls|local|terraform|external|archive|template)_", rtype) or rtype == "terraform_data":
                        continue
                    named = re.search(r'^\s*(?:name|display_name)\s*=\s*"([^"${}]+)"', body, re.M)
                    # the resource's real name when it is written out, else its Terraform name
                    name = named.group(1) if named else _pretty(rtype) if local in _GENERIC else local
                    aid = platform_id("tf", folder, f"{rtype}.{local}")
                    self.add(aid, name, rel, _line(text, m.start()), "Terraform", rtype, category_of(rtype),
                             folder=folder or ".")
                    scope.setdefault(folder, {})[f"{rtype}.{local}"] = aid
                bodies.append((aid, folder, rel, _line(text, m.start()), body))
        self.terraform_access(bodies, scope, texts)
        for aid, folder, rel, line, body in bodies:
            if folder.startswith("@module:"):  # module -> the resources it creates
                for child in scope.get(folder[8:], {}).values():
                    self.link(aid, child, EdgeKind.contains, rel, line, "Terraform module")
                continue
            known = scope.get(folder, {})
            for ref in set(re.findall(r"(?<![\w.])((?:module\.)?[a-z][a-z0-9]*_[a-z0-9_]+\.[A-Za-z_][\w-]*|module\.[\w-]+)", body)):
                if ref in known:
                    self.link(aid, known[ref], EdgeKind.depends_on, rel, line, f"references {ref}")

    def terraform_access(self, bodies: list[tuple[str, str, str, int, str]], scope: dict[str, dict[str, str]],
                         texts: dict[str, list[str]] | None = None) -> None:
        """Role assignments, Databricks and Snowflake grants and permissions, Key Vault access policies."""
        scopes: dict[str, hcl.Scope] = {}

        def hcl_scope(folder: str) -> hcl.Scope:
            if folder not in scopes:
                resources = {}
                for text in (texts or {}).get(folder, []):
                    for m in re.finditer(r'^\s*resource\s+"([^"]+)"\s+"([^"]+)"\s*\{', text, re.M):
                        resources[f"{m.group(1)}.{m.group(2)}"] = text[m.end(): _blocks(text, m.start()) - 1]
                scopes[folder] = hcl.Scope(hcl.locals_of((texts or {}).get(folder, [])), resources)
            return scopes[folder]

        for aid, folder, rel, line, body in bodies:
            if folder.startswith("@module:") or aid not in self.catalog.assets:
                continue
            rtype = self.catalog.assets[aid].properties.get("type", "")
            known = scope.get(folder, {})
            ev = Evidence(source=rel, line=line, detail=f"Terraform {rtype}")
            if rtype == "azurerm_role_assignment":
                role = _tf_string(body, "role_definition_name") or AZURE_ROLES.get(
                    (_tf_attr(body, "role_definition_id") or "").strip('"').rsplit("/", 1)[-1].lower(),
                    _tf_attr(body, "role_definition_id") or "role")
                target = self.tf_target(_tf_attr(body, "scope"), known, rel, line)
                who = self.tf_principal(_tf_attr(body, "principal_id"), known, ev)
                if target and who:
                    access.grant(self.catalog, who, target, [role], ev, scope="azure")
                    self.catalog.assets[aid].properties.update(role=role)
            elif rtype in ("databricks_grants", "databricks_grant"):
                target = self.uc_target(body, known)
                blocks = re.findall(r"\bgrant\s*\{([^{}]*)\}", body) if rtype == "databricks_grants" else [body]
                for block in blocks:
                    who = _tf_string(block, "principal") or _tf_attr(block, "principal")
                    privs = re.findall(r'"([A-Z_ ]+)"', _tf_attr(block, "privileges") or "")
                    if target and who:
                        pid = access.principal(self.catalog, who.strip('"'), "group", ev)
                        access.grant(self.catalog, pid, target, privs, ev, scope="unity catalog")
            elif rtype == "databricks_permissions":
                target = None
                for key in _PERMISSION_TARGETS:
                    if value := _tf_attr(body, key):
                        target = self.tf_target(value, known, rel, line, label=key.replace("_id", "").replace("_", " "))
                        break
                for block in re.findall(r"\baccess_control\s*\{([^{}]*)\}", body):
                    who = next(((k, v) for k in ("group_name", "user_name", "service_principal_name")
                                if (v := _tf_string(block, k) or _tf_attr(block, k))), None)
                    level = _tf_string(block, "permission_level")
                    if target and who and level:
                        pid = access.principal(self.catalog, who[1].strip('"'), who[0].replace("_name", "").replace("_", " "), ev)
                        access.grant(self.catalog, pid, target, [level], ev, scope="databricks workspace")
            elif rtype == "snowflake_grant_privileges_to_account_role":
                self.snowflake_grant(hcl_scope(folder), body, ev)
            elif rtype == "snowflake_grant_account_role":
                sc = hcl_scope(folder)
                attrs, _ = hcl.parse_object(body, 0)
                for each in sc.instances(body):
                    role = _known(sc.value(attrs.get("role_name"), each))
                    parent = _known(sc.value(attrs.get("parent_role_name"), each))
                    user = _known(sc.value(attrs.get("user_name"), each))
                    if role and (parent or user):
                        role_id = access.principal(self.catalog, role, "Snowflake role", ev)
                        who = access.principal(self.catalog, parent or user, "Snowflake role" if parent else "Snowflake user", ev)
                        access.member(self.catalog, who, role_id, ev)
            elif rtype in ("azurerm_key_vault_access_policy", "azurerm_key_vault"):
                blocks = [body] if rtype == "azurerm_key_vault_access_policy" else re.findall(r"\baccess_policy\s*\{([^{}]*)\}", body)
                vault = self.tf_target(_tf_attr(body, "key_vault_id"), known, rel, line) if rtype.endswith("policy") else aid
                for block in blocks:
                    who = self.tf_principal(_tf_attr(block, "object_id"), known, ev)
                    privs = [f"{kind} {perm}" for kind in ("secret", "key", "certificate", "storage")
                             for perm in re.findall(r'"(\w+)"', _tf_attr(block, f"{kind}_permissions") or "")]
                    if vault and who and privs:
                        access.grant(self.catalog, who, vault, privs, ev, scope="key vault")

    def snowflake_grant(self, sc: hcl.Scope, body: str, ev: Evidence) -> None:
        """snowflake_grant_privileges_to_account_role, for each instance of its for_each."""
        attrs, _ = hcl.parse_object(body, 0)
        for each in sc.instances(body):
            role = _known(sc.value(attrs.get("account_role_name"), each))
            if not role:
                continue
            privs = sc.value(attrs.get("privileges"), each)
            privs = [str(p) for p in privs] if isinstance(privs, list) else []
            if sc.value(attrs.get("all_privileges"), each) == "true":
                privs = ["ALL PRIVILEGES"]
            target, suffix = self.snowflake_target(sc, attrs, each)
            if target and privs:
                pid = access.principal(self.catalog, role, "Snowflake role", ev)
                access.grant(self.catalog, pid, target, [p + suffix for p in privs], ev, scope="snowflake")

    def snowflake_target(self, sc: hcl.Scope, attrs: dict[str, Any], each: Any) -> tuple[str | None, str]:
        """What a Snowflake grant is on: the account, a database, warehouse or schema, a table, or all or
        future objects of a schema or database (the suffix says which)."""
        def sf(kind: str, name: Any, label: str | None = None) -> str | None:
            name = hcl.plain(name) if name else ""
            return access.securable(self.catalog, kind, name, None, technology="Snowflake", label=label) if name else None

        if sc.value(attrs.get("on_account"), each) == "true":
            return sf("account", "snowflake account"), ""
        if (obj := sc.value(attrs.get("on_account_object"), each)) and isinstance(obj, dict):
            kind = str(obj.get("object_type", "")).lower()
            return (sf("catalog", obj.get("object_name"), "database") if kind == "database"
                    else sf(kind or "object", obj.get("object_name"), "warehouse" if kind == "warehouse" else None)), ""
        if (obj := sc.value(attrs.get("on_schema"), each)) and isinstance(obj, dict):
            if obj.get("schema_name"):
                return sf("schema", obj["schema_name"]), ""
            for key, word in (("all_schemas_in_database", "all"), ("future_schemas_in_database", "future")):
                if obj.get(key):
                    return sf("catalog", obj[key], "database"), f" ({word} schemas)"
        if (obj := sc.value(attrs.get("on_schema_object"), each)) and isinstance(obj, dict):
            if obj.get("object_name"):
                kind = str(obj.get("object_type", "TABLE")).lower()
                name = hcl.plain(obj["object_name"])
                if kind in ("table", "view", "dynamic table", "materialized view") and name.count(".") == 2:
                    return self.catalog.add_table(name, SOURCE).id, ""
                return sf(kind, name), ""
            for word in ("all", "future"):
                inner = obj.get(word)
                if isinstance(inner, dict):
                    plural = str(inner.get("object_type_plural", "objects")).lower()
                    if inner.get("in_schema"):
                        return sf("schema", inner["in_schema"]), f" ({word} {plural})"
                    if inner.get("in_database"):
                        return sf("catalog", inner["in_database"], "database"), f" ({word} {plural})"
        return None, ""

    def tf_target(self, value: str | None, known: dict[str, str], rel: str, line: int, label: str = "scope") -> str | None:
        """The asset a Terraform expression points to: a resource of the module, or a named scope."""
        if not value:
            return None
        if m := re.search(r"(?<![\w.])([a-z][a-z0-9]*_[a-z0-9_]+\.[A-Za-z_][\w-]*)", value):
            if m.group(1) in known:
                return known[m.group(1)]
        text = value.strip().strip('"')
        if d := re.search(r"data\.([a-z][a-z0-9]*_[a-z0-9_]+)\.([A-Za-z_][\w-]*)", text):
            # an existing resource read by a data source, and maybe a part of it (a queue of the account)
            part = re.search(r"\}?/([\w/-]+)$", text)
            name = f"{d.group(2)} ({_pretty(d.group(1))}, existing)" + (f" / {part.group(1).split('/')[-1]}" if part else "")
            aid = platform_id("tf", "existing", d.group(1), d.group(2) + (f"/{part.group(1)}" if part else ""))
            self.add(aid, name, rel, line, "Terraform", d.group(1), category_of(d.group(1)))
            return aid
        aid = platform_id("tf", "scope", text)
        self.add(aid, text, rel, line, "Terraform", label, "security" if "subscription" in text or "group" in text else "other")
        return aid

    def tf_principal(self, value: str | None, known: dict[str, str], ev: Evidence) -> str | None:
        """Who a role or access policy is given to: a managed identity of a resource, a group, a variable."""
        if not value:
            return None
        m = re.search(r"(?<![\w.])(data\.)?([a-z][a-z0-9]*_[a-z0-9_]+)\.([A-Za-z_][\w-]*)", value)
        if m and not m.group(1) and f"{m.group(2)}.{m.group(3)}" in known:
            res = self.catalog.assets[known[f"{m.group(2)}.{m.group(3)}"]]
            kind = ("managed identity" if "principal_id" in value and "identity" in value or m.group(2).endswith("identity")
                    else "group" if "group" in m.group(2) else "service principal" if "service_principal" in m.group(2)
                    else "identity")
            label = _pretty(res.properties.get("type", ""))
            name = res.name if res.name == label else f"{label} {res.name}"
            name = f"{name} ({kind})" if kind == "managed identity" else name
            return access.principal(self.catalog, name, kind, ev, principal_resource=res.id)
        if re.search(r"(azurerm|azuread)_client_config", value):
            return access.principal(self.catalog, "Terraform deployer (the identity running Terraform)", "identity", ev)
        if m and m.group(1):  # data.azuread_group.analysts.object_id: an existing directory object
            kind = "group" if "group" in m.group(2) else "service principal" if "service_principal" in m.group(2) else "user" if "user" in m.group(2) else "identity"
            return access.principal(self.catalog, m.group(3), kind, ev, source_type=m.group(2))
        text = value.strip().strip('"')
        if re.search(r"azurerm_client_config|azuread_client_config", text):
            return access.principal(self.catalog, "Terraform deployer (the identity running Terraform)", "identity", ev)
        if v := re.match(r"var\.([\w-]+)", text):
            return access.principal(self.catalog, f"{v.group(1)} (variable)", "identity (variable)", ev, expression=text)
        if lc := re.match(r"local\.([\w-]+)", text):  # a map of identities: one per instance of the for_each
            return access.principal(self.catalog, f"{lc.group(1)} (each of them)", "identities (map)", ev, expression=text)
        if text.startswith("each."):
            return access.principal(self.catalog, "each identity of the loop", "identities (map)", ev, expression=text)
        return access.principal(self.catalog, text, "identity", ev)

    def uc_target(self, body: str, known: dict[str, str]) -> str | None:
        for key in _UC_TARGETS:
            value = _tf_attr(body, key)
            if not value:
                continue
            if m := re.search(r"(?<![\w.])([a-z][a-z0-9]*_[a-z0-9_]+\.[A-Za-z_][\w-]*)", value):
                if m.group(1) in known:
                    return known[m.group(1)]
            name = value.strip().strip('"')
            if key in ("table", "view"):
                return self.catalog.add_table(name, SOURCE).id
            return access.securable(self.catalog, key.replace("_", " "), name, None)
        return None

    def _module_category(self, folder: Path) -> str:
        cats = Counter(category_of(t) for f in folder.glob("*.tf") if f.is_file()
                       for t in re.findall(r'^\s*resource\s+"([^"]+)"', f.read_text(encoding="utf-8", errors="replace"), re.M))
        cats.pop("other", None)
        return cats.most_common(1)[0][0] if cats else "other"

    # --- Bicep ----------------------------------------------------------------------------------

    def bicep(self, files: list[Path]) -> None:
        defined: dict[str, dict[str, str]] = {}
        pending: list[tuple[str, str, str, int, str]] = []
        roles: list[tuple[str, str, int, str]] = []
        for path in files:
            text, rel = path.read_text(encoding="utf-8", errors="replace"), self.rel(path)
            symbols: dict[str, str] = {}
            pat = re.compile(r"^\s*(resource|module)\s+(\w+)\s+'([^']+)'\s*(existing\s*)?=\s*(?:if\s*\(.*?\)\s*)?(?:\[\s*for\b[^:]*:\s*)?\{", re.M)
            for m in pat.finditer(text):
                what, sym, target, existing = m.group(1), m.group(2), m.group(3), m.group(4)
                body = text[m.end() - 1: _blocks(text, m.end() - 1)]
                line = _line(text, m.start())
                if what == "module":
                    aid = platform_id("bicep", rel, sym)
                    mod = (path.parent / target).resolve() if not re.match(r"\w+:", target) else None
                    mod_rel = self.rel(mod) if mod and mod.is_file() and mod.is_relative_to(self.root) else None
                    category = self._bicep_category(mod) if mod_rel else "other"
                    self.add(aid, sym, rel, line, "Bicep", "module", category, source=target)
                    if mod_rel:
                        pending.append((aid, f"@module:{mod_rel}", rel, line, ""))
                else:
                    if existing:
                        continue
                    rtype = target.split("@")[0]
                    if rtype == "Microsoft.Resources/deployments":
                        continue
                    aid = platform_id("bicep", rel, sym)
                    self.add(aid, sym, rel, line, "Bicep", rtype, category_of(rtype))
                symbols[sym] = aid
                pending.append((aid, rel, rel, line, body))
                if not existing and what == "resource" and target.lower().startswith("microsoft.authorization/roleassignments"):
                    roles.append((aid, rel, line, body))
            defined[rel] = symbols
        for aid, scope, rel, line, body in pending:
            if scope.startswith("@module:"):
                for child in defined.get(scope[8:], {}).values():
                    self.link(aid, child, EdgeKind.contains, rel, line, "Bicep module")
                continue
            for sym in set(re.findall(r"\b(\w+)\.(?:id|name|outputs|properties|identity)\b", body)):
                if sym in defined.get(scope, {}):
                    self.link(aid, defined[scope][sym], EdgeKind.depends_on, rel, line, f"references {sym}")
        for aid, rel, line, body in roles:  # who gets which role on what
            known = defined.get(rel, {})
            ev = Evidence(source=rel, line=line, detail="Bicep role assignment")
            role_m = re.search(r"roleDefinitionId\s*:\s*(.+)", body)
            guid = re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", role_m.group(1), re.I) if role_m else None
            role = AZURE_ROLES.get(guid.group(0).lower(), guid.group(0)) if guid else (role_m.group(1).strip() if role_m else "role")
            scope_m = re.search(r"^\s*scope\s*:\s*(\w+)", body, re.M)
            target = known.get(scope_m.group(1)) if scope_m else None
            who_m = re.search(r"principalId\s*:\s*(\w+)(\.identity\.principalId|\.outputs\.\w+|\.properties\.principalId)?", body)
            if not (target and who_m):
                continue
            if who_m.group(1) in known:
                res = self.catalog.assets[known[who_m.group(1)]]
                who = access.principal(self.catalog, f"{res.name} (managed identity)", "managed identity", ev, principal_resource=res.id)
            else:
                who = access.principal(self.catalog, who_m.group(1), "identity (parameter)", ev)
            access.grant(self.catalog, who, target, [role], ev, scope="azure")
            self.catalog.assets[aid].properties.update(role=role)

    def _bicep_category(self, path: Path) -> str:
        cats = Counter(category_of(t.split("@")[0]) for t in
                       re.findall(r"^\s*resource\s+\w+\s+'([^']+)'", path.read_text(encoding="utf-8", errors="replace"), re.M))
        cats.pop("other", None)
        return cats.most_common(1)[0][0] if cats else "other"

    # --- ARM templates --------------------------------------------------------------------------

    def arm(self, path: Path, data: dict[str, Any]) -> None:
        rel = self.rel(path)
        self.claimed.add(rel)
        for i, r in enumerate(data.get("resources") or []):
            if not isinstance(r, dict) or not isinstance(r.get("type"), str):
                continue
            rtype = r["type"]
            if rtype.count("/") > 1 or rtype == "Microsoft.Resources/deployments":
                continue  # child resources (factory pipelines, secrets...) belong to their parent
            name = r.get("name") if isinstance(r.get("name"), str) and not r["name"].startswith("[") else None
            name = name or f"{rtype.split('/')[-1]} {i + 1}"
            self.add(platform_id("arm", rel, name), name, rel, None, "ARM", rtype, category_of(rtype))

    # --- Kubernetes and Helm --------------------------------------------------------------------

    def kubernetes(self, path: Path, docs: list[dict[str, Any]]) -> None:
        rel = self.rel(path)
        self.claimed.add(rel)
        for doc in docs:
            kind, meta = str(doc["kind"]), doc.get("metadata") or {}
            name = meta.get("name") if isinstance(meta, dict) else None
            if not isinstance(name, str) or kind.lower() in ("kustomization", "list"):
                continue
            low = kind.lower()
            category = next((c for c, kinds in _K8S_KINDS.items() if low in kinds), "kubernetes")
            spec = doc.get("spec") if isinstance(doc.get("spec"), dict) else {}
            pod = _pod_spec(low, spec)
            images = sorted({c.get("image") for c in (pod.get("containers") or []) if isinstance(c, dict) and isinstance(c.get("image"), str)})
            ports = sorted({p.get("containerPort") for c in (pod.get("containers") or []) if isinstance(c, dict)
                            for p in (c.get("ports") or []) if isinstance(p, dict) and p.get("containerPort")})
            aid = platform_id("k8s", low, name)
            self.add(aid, name, rel, None, "Kubernetes", kind, category, namespace=meta.get("namespace"),
                     images=images, ports=ports, replicas=spec.get("replicas") if low in _WORKLOADS else None)
            self.k8s.append((rel, aid, low, doc, spec, pod))

    def link_kubernetes(self) -> None:
        objects = self.k8s
        labels = [(aid, (pod_labels or {})) for rel, aid, low, doc, spec, pod in objects if low in _WORKLOADS
                  for pod_labels in [_template_labels(low, spec)]]
        names = {(low, (doc.get("metadata") or {}).get("name")): aid for _, aid, low, doc, _, _ in objects}

        def matching(selector: dict[str, Any]) -> list[str]:
            return [aid for aid, lab in labels if selector and all(lab.get(k) == v for k, v in selector.items())]

        for rel, aid, low, doc, spec, pod in objects:
            if low == "service":
                for w in matching(spec.get("selector") or {}):
                    self.link(aid, w, EdgeKind.depends_on, rel, None, "service selector")
            elif low in ("ingress", "httproute", "virtualservice"):
                for svc in {v.split(".")[0] for v in _strings(spec)}:
                    if ("service", svc) in names:
                        self.link(aid, names[("service", svc)], EdgeKind.depends_on, rel, None, f"routes to {svc}")
            elif low in ("networkpolicy", "authorizationpolicy", "peerauthentication"):
                sel = (spec.get("podSelector") or spec.get("selector") or {})
                sel = sel.get("matchLabels") or {} if isinstance(sel, dict) else {}
                for w in (matching(sel) if sel else [a for a, _ in labels]):
                    self.link(aid, w, EdgeKind.secures, rel, None, f"{doc['kind']} applies")
            elif low in ("rolebinding", "clusterrolebinding"):
                role = (doc.get("roleRef") or {}).get("name")
                for key in (("role", role), ("clusterrole", role)):
                    if key in names:
                        self.link(aid, names[key], EdgeKind.depends_on, rel, None, "role binding")
            elif low in _WORKLOADS:
                sa = pod.get("serviceAccountName")
                if ("serviceaccount", sa) in names:
                    self.link(aid, names[("serviceaccount", sa)], EdgeKind.depends_on, rel, None, "service account")
                for ref in _pod_refs(pod):
                    for k in ("configmap", "secret", "persistentvolumeclaim"):
                        if (k, ref) in names:
                            self.link(aid, names[(k, ref)], EdgeKind.depends_on, rel, None, f"uses {k} {ref}")

    def helm(self, path: Path, data: dict[str, Any]) -> None:
        rel = self.rel(path)
        templates = len(list((path.parent / "templates").glob("*.y*ml"))) if (path.parent / "templates").is_dir() else 0
        deps = [d.get("name") for d in data.get("dependencies") or [] if isinstance(d, dict)]
        self.add(platform_id("helm", str(data["name"])), str(data["name"]), rel, None, "Helm", "chart", "kubernetes",
                 version=data.get("version"), templates=templates, dependencies=deps)
        for t in [*path.parent.glob("values*.y*ml"), *(path.parent / "templates").rglob("*")]:
            if t.is_file():
                self.claimed.add(self.rel(t))

    # --- containers -----------------------------------------------------------------------------

    def dockerfile(self, path: Path) -> None:
        text, rel = path.read_text(encoding="utf-8", errors="replace"), self.rel(path)
        bases = re.findall(r"^\s*FROM\s+(?:--\S+\s+)*(\S+)", text, re.M | re.I)
        if not bases:
            return
        folder = path.parent.relative_to(self.root).as_posix()
        name = path.parent.name if folder != "." else self.root.name
        ports = re.findall(r"^\s*EXPOSE\s+(.+)$", text, re.M | re.I)
        self.add(platform_id("docker", folder, path.name), name, rel, 1, "Docker", "image", _image_category(" ".join(bases)),
                 base_images=sorted(set(bases)), ports=" ".join(ports).split() or None)

    def compose(self, path: Path, data: dict[str, Any]) -> None:
        rel = self.rel(path)
        services = data.get("services") or {}
        ids = {}
        for name, svc in services.items():
            if not isinstance(svc, dict):
                continue
            image = svc.get("image") if isinstance(svc.get("image"), str) else None
            ports = [str(p) for p in svc.get("ports") or [] if isinstance(p, (str, int))]
            ids[name] = platform_id("compose", name)
            self.add(ids[name], name, rel, getattr(svc, "line", None), "Docker Compose", "service",
                     _image_category(image or name), image=image, ports=ports, build=bool(svc.get("build")))
        for name, svc in services.items():
            if isinstance(svc, dict) and name in ids:
                deps = svc.get("depends_on") or []
                for dep in (deps if isinstance(deps, list) else list(deps)):
                    if dep in ids:
                        self.link(ids[name], ids[dep], EdgeKind.depends_on, rel, None, "depends_on")

    # --- data pipelines: Data Factory, Synapse, Fabric, Databricks jobs -----------------------

    def data_factory(self, path: Path, data: dict[str, Any]) -> bool:
        """An item of a Data Factory, Synapse or Fabric pipeline repository, read by its shape."""
        props = data.get("properties") if isinstance(data.get("properties"), dict) else None
        if props is None:
            return False
        rel = self.rel(path)
        low = rel.lower()
        tech = ("Fabric" if ".datapipeline" in low or "fabric" in low else "Synapse" if "synapse" in low
                else "Data Factory")
        name = data.get("name") if isinstance(data.get("name"), str) else (
            path.parent.stem if path.stem == "pipeline-content" else path.stem)
        if isinstance(props.get("activities"), list):
            acts = [a for a in props["activities"] if isinstance(a, dict)]
            aid = platform_id("pipeline", tech, name)
            self.add(aid, name, rel, None, tech, "data pipeline", "data", activities=len(acts),
                     activity_types=sorted({str(a.get("type")) for a in acts if a.get("type")}),
                     description=props.get("description"))
        elif isinstance(props.get("pipelines"), list) and "trigger" in str(props.get("type", "")).lower():
            aid = platform_id("trigger", tech, name)
            self.add(aid, name, rel, None, tech, str(props["type"]), "data", runtime_state=props.get("runtimeState"))
        elif isinstance(props.get("linkedServiceName"), dict):
            aid = platform_id("dataset", tech, name)
            self.add(aid, name, rel, None, tech, f"dataset {props.get('type', '')}".strip(), "data")
        elif isinstance(props.get("typeProperties"), dict) and isinstance(props.get("type"), str):
            aid = platform_id("linked", tech, name)
            self.add(aid, name, rel, None, tech, f"linked service {props['type']}", category_of(props["type"]))
        else:
            return False
        self.refs.append((aid, rel, tech, data))
        return True

    def bundle(self, path: Path, data: dict[str, Any]) -> None:
        """A Databricks Asset Bundle: jobs, tasks, clusters (and their security mode), pipelines, targets, permissions."""
        rel = self.rel(path)
        self.claimed.add(rel)
        name = str((data.get("bundle") or {}).get("name") or path.parent.name)
        targets = sorted((data.get("targets") or {}).keys()) if isinstance(data.get("targets"), dict) else []
        bid = platform_id("bundle", name)
        self.add(bid, name, rel, 1, "Databricks", "asset bundle", "cicd", targets=targets,
                 run_as=json.dumps(data.get("run_as")) if data.get("run_as") else None)
        resources = data.get("resources") or {}
        ev = Evidence(source=rel, line=1, detail="Databricks bundle permissions")
        for key, job in (resources.get("jobs") or {}).items():
            if not isinstance(job, dict):
                continue
            jname = str(job.get("name") or key).split("-${")[0]
            jid = platform_id("databricks-job", jname)
            tasks = [t for t in job.get("tasks") or [] if isinstance(t, dict)]
            self.add(jid, jname, rel, getattr(job, "line", None), "Databricks", "job", "data",
                     tasks=[t.get("task_key") for t in tasks][:40],
                     task_types=sorted({k for t in tasks for k in t if k.endswith("_task")}),
                     schedule=(job.get("schedule") or {}).get("quartz_cron_expression") if isinstance(job.get("schedule"), dict) else None)
            self.link(bid, jid, EdgeKind.deploys, rel, None, "bundle resource")
            for jc in job.get("job_clusters") or []:
                cluster = (jc or {}).get("new_cluster") or {}
                cid = platform_id("databricks-cluster", jname, str(jc.get("job_cluster_key")))
                auto = cluster.get("autoscale") or {}
                self.add(cid, f"{jname} / {jc.get('job_cluster_key')}", rel, getattr(jc, "line", None), "Databricks", "job cluster",
                         "compute", data_security_mode=cluster.get("data_security_mode"), node_type=cluster.get("node_type_id"),
                         spark_version=cluster.get("spark_version"),
                         workers=f"{auto.get('min_workers')}-{auto.get('max_workers')}" if auto else cluster.get("num_workers"))
                self.link(jid, cid, EdgeKind.depends_on, rel, None, "runs on")
            for perm in job.get("permissions") or []:
                self.bundle_permission(perm, jid, ev)
        for key, pipe in (resources.get("pipelines") or {}).items():
            if isinstance(pipe, dict):
                pid = platform_id("databricks-pipeline", str(pipe.get("name") or key))
                self.add(pid, str(pipe.get("name") or key), rel, getattr(pipe, "line", None), "Databricks", "pipeline (DLT)", "data",
                         catalog=pipe.get("catalog"), target=pipe.get("target") or pipe.get("schema"),
                         serverless=pipe.get("serverless"))
                self.link(bid, pid, EdgeKind.deploys, rel, None, "bundle resource")
                for perm in pipe.get("permissions") or []:
                    self.bundle_permission(perm, pid, ev)
        for perm in data.get("permissions") or []:
            self.bundle_permission(perm, bid, ev)

    def bundle_permission(self, perm: Any, target: str, ev: Evidence) -> None:
        if not isinstance(perm, dict) or not perm.get("level"):
            return
        for key in ("group_name", "user_name", "service_principal_name"):
            if perm.get(key):
                pid = access.principal(self.catalog, str(perm[key]), key.replace("_name", "").replace("_", " "), ev)
                access.grant(self.catalog, pid, target, [str(perm["level"])], ev, scope="databricks workspace")

    def databricks_job(self, path: Path, data: dict[str, Any]) -> bool:
        tasks = data.get("tasks")
        if not (isinstance(tasks, list) and tasks and all(isinstance(t, dict) and "task_key" in t for t in tasks)):
            return False
        rel = self.rel(path)
        name = data.get("name") if isinstance(data.get("name"), str) else path.stem
        self.add(platform_id("databricks-job", name), name, rel, None, "Databricks", "job", "data",
                 tasks=[t["task_key"] for t in tasks][:40],
                 task_types=sorted({k for t in tasks for k in t if k.endswith("_task")}))
        return True

    def link_data_pipelines(self) -> None:
        """Pipelines use datasets and linked services; triggers start pipelines; datasets use linked services."""
        by_name = {(tech, self.catalog.assets[aid].name): aid for aid, _, tech, _ in self.refs}
        for aid, rel, tech, data in self.refs:
            for ref in set(re.findall(r'"referenceName":\s*"([^"]+)"', json.dumps(data))):
                if (tech, ref) in by_name:
                    self.link(aid, by_name[(tech, ref)], EdgeKind.uses, rel, None, f"references {ref}")

    # --- CI/CD ----------------------------------------------------------------------------------

    def pipeline(self, path: Path, technology: str, data: Any, text: str) -> None:
        rel = self.rel(path)
        jobs, triggers, envs = _pipeline_shape(technology, data, text)
        is_template = technology == "Azure DevOps" and isinstance(data, dict) and not any(
            k in data for k in ("trigger", "pr", "schedules", "resources", "name", "pool")) and "parameters" in data
        name = (data.get("name") if isinstance(data, dict) and isinstance(data.get("name"), str) and "$(" not in data["name"]
                else None) or path.stem.replace(".yml", "")
        tools = [t for t, p in TOOLS if re.search(p, text, re.I)]
        aid = platform_id("cicd", rel)
        self.add(aid, name, rel, 1, technology, "pipeline template" if is_template else "pipeline", "cicd",
                 action="deploys" if _DEPLOY_VERBS.search(text) else "validates",
                 triggers=triggers, jobs=jobs[:40], environments=envs, tools=tools,
                 deploys_to=sorted({TOOL_TARGET[t] for t in tools if t in TOOL_TARGET}))
        self.pipelines.append((aid, rel, text))

    def link_pipelines(self) -> None:
        """A pipeline deploys what the files it names define, and uses the templates it includes."""
        asset_files = {f: ids for f, ids in self.by_file.items()}
        pipeline_files = {rel: aid for aid, rel, _ in self.pipelines}
        for aid, rel, text in self.pipelines:
            here = Path(rel).parent
            for m in re.finditer(r"^\s*-?\s*(?:template|include|local|uses)\s*:\s*['\"]?(\.{0,2}/?[\w./-]+\.ya?ml)", text, re.M):
                for cand in {(here / m.group(1)).as_posix(), m.group(1).lstrip("./")}:
                    cand = _normalise(cand)
                    if cand in pipeline_files:
                        self.link(aid, pipeline_files[cand], EdgeKind.uses, rel, _line(text, m.start()), "pipeline template")
            linked = 0
            flagged = {t.rstrip("/").lstrip("./") for t in _FLAG_PATH.findall(text)}
            for token in {t.rstrip("/").lstrip("./") for t in _PATHISH.findall(text)} | flagged:
                if not token or (len(token) < 5 and token not in flagged) or token.startswith(("http", "www.", "$(", "${")) or token.count("/") > 8:
                    continue
                for f, ids in asset_files.items():
                    if f in pipeline_files or not (f == token or f.startswith(token + "/") or f.endswith("/" + token)):
                        continue
                    for target in ids:
                        if linked < 300:
                            action = self.catalog.assets[aid].properties.get("action", "deploys")
                            self.link(aid, target, EdgeKind.deploys, rel, None, f"names {token}", action=action)
                            linked += 1


def _pretty(rtype: str) -> str:
    """azurerm_databricks_access_connector -> Databricks access connector."""
    words = rtype.split("_")[1:] if "_" in rtype else [rtype]
    text = " ".join(words).replace("databricks", "Databricks").replace("data factory", "Data Factory")
    return text[:1].upper() + text[1:]


def _known(value: Any) -> str | None:
    """A name ONTOGEN could read: not empty, not only a placeholder such as <role>."""
    text = str(value or "").strip('"')
    return text if text and not re.fullmatch(r"(<[^>]*>[\s._-]*)+", text) else None


def _tf_attr(body: str, key: str) -> str | None:
    """The raw value of `key = ...` at the start of a line (a list may span lines)."""
    m = re.search(rf"^\s*{key}\s*=\s*(\[[^\]]*\]|[^\n]+)", body, re.M)
    return m.group(1).strip() if m else None


def _tf_string(body: str, key: str) -> str | None:
    m = re.search(rf'^\s*{key}\s*=\s*"([^"$]+)"', body, re.M)
    return m.group(1) if m else None


def _in_chart(path: Path, root: Path) -> bool:
    return any((p / "Chart.yaml").is_file() for p in path.parents if p.is_relative_to(root))


def _normalise(path: str) -> str:
    parts: list[str] = []
    for p in path.split("/"):
        if p == "..":
            if parts:
                parts.pop()
        elif p not in ("", "."):
            parts.append(p)
    return "/".join(parts)


def _image_category(image: str) -> str:
    for cat, pattern in _IMAGE_CATEGORY:
        if re.search(pattern, image.lower()):
            return cat
    return "compute"


def _pod_spec(kind: str, spec: dict[str, Any]) -> dict[str, Any]:
    if kind == "pod":
        return spec
    if kind == "cronjob":
        spec = ((spec.get("jobTemplate") or {}).get("spec") or {})
    tpl = spec.get("template") or {}
    return (tpl.get("spec") or {}) if isinstance(tpl, dict) else {}


def _template_labels(kind: str, spec: dict[str, Any]) -> dict[str, Any]:
    if kind == "cronjob":
        spec = ((spec.get("jobTemplate") or {}).get("spec") or {})
    tpl = spec.get("template") or {}
    return ((tpl.get("metadata") or {}).get("labels") or {}) if isinstance(tpl, dict) else {}


def _strings(obj: Any) -> Iterable[str]:
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)


def _pod_refs(pod: dict[str, Any]) -> set[str]:
    refs = set()
    for v in pod.get("volumes") or []:
        if isinstance(v, dict):
            for key, field in (("configMap", "name"), ("secret", "secretName"), ("persistentVolumeClaim", "claimName")):
                if isinstance(v.get(key), dict) and v[key].get(field):
                    refs.add(v[key][field])
    for c in pod.get("containers") or []:
        if isinstance(c, dict):
            for e in c.get("envFrom") or []:
                for key in ("configMapRef", "secretRef"):
                    if isinstance(e, dict) and isinstance(e.get(key), dict) and e[key].get("name"):
                        refs.add(e[key]["name"])
    return refs


def _pipeline_shape(technology: str, data: Any, text: str) -> tuple[list[str], list[str], list[str]]:
    """Job names, triggers and deployment environments of a pipeline."""
    jobs: list[str] = []
    triggers: list[str] = []
    envs: set[str] = set()
    if technology == "Jenkins":
        return re.findall(r"""stage\s*\(\s*['"]([^'"]+)""", text), [], []
    if not isinstance(data, dict):
        return jobs, triggers, []
    if technology == "GitHub Actions":
        on = data.get("on", data.get(True))
        triggers = list(on) if isinstance(on, dict) else ([on] if isinstance(on, str) else list(on or []))
        for jid, job in (data.get("jobs") or {}).items():
            jobs.append(job.get("name") if isinstance(job, dict) and isinstance(job.get("name"), str) else jid)
            env = job.get("environment") if isinstance(job, dict) else None
            env = env.get("name") if isinstance(env, dict) else env
            if isinstance(env, str):
                envs.add(env)
    elif technology == "Azure DevOps":
        for key in ("trigger", "pr", "schedules"):
            if data.get(key) not in (None, "none"):
                triggers.append(key)
        if isinstance(data.get("resources"), dict) and data["resources"].get("pipelines"):
            triggers.append("pipeline")
        for stage in data.get("stages") or []:
            if isinstance(stage, dict):
                jobs.append(stage.get("displayName") or stage.get("stage") or stage.get("template") or "stage")
        for job in data.get("jobs") or []:
            if isinstance(job, dict):
                jobs.append(job.get("displayName") or job.get("job") or job.get("deployment") or job.get("template") or "job")
        envs |= set(re.findall(r"^\s*environment\s*:\s*['\"]?([\w${}().-]+)", text, re.M))
    elif technology == "GitLab CI":
        reserved = {"stages", "variables", "include", "default", "workflow", "image", "services", "before_script",
                    "after_script", "cache"}
        jobs = [k for k, v in data.items() if isinstance(k, str) and k not in reserved and not k.startswith(".")
                and isinstance(v, dict)]
        triggers = [str(s) for s in data.get("stages") or []]
        envs |= {v["environment"] if isinstance(v.get("environment"), str) else (v.get("environment") or {}).get("name")
                 for v in data.values() if isinstance(v, dict) and v.get("environment")} - {None}
    return [str(j) for j in jobs], [str(t) for t in triggers], sorted(e for e in envs if isinstance(e, str))


def _ci_kind(rel: str, data: Any) -> str | None:
    """Which CI/CD system a YAML file belongs to, if any."""
    low = rel.lower()
    if Path(low).name.startswith("cloudbuild") and isinstance(data, dict) and "steps" in data:
        return "Cloud Build"
    if "/.github/workflows/" in f"/{low}" and isinstance(data, dict) and "jobs" in data:
        return "GitHub Actions"
    if low.endswith(".gitlab-ci.yml") or (isinstance(data, dict) and "stages" in data and any(
            isinstance(v, dict) and "script" in v for v in data.values())):
        return "GitLab CI"
    if not isinstance(data, dict):
        return None
    shape = any(k in data for k in ("stages", "jobs", "steps"))
    ado = any(k in data for k in ("trigger", "pr", "pool", "resources", "extends", "parameters", "variables", "schedules"))
    if shape and (ado or "azure-pipelines" in low or "/devops/" in f"/{low}" or "/pipelines/" in f"/{low}"):
        steps = json.dumps(data, default=str)
        if re.search(r'"(task|script|bash|pwsh|powershell|template|checkout|deployment|job|stage)"', steps):
            return "Azure DevOps"
    return None


def _yaml_docs(text: str) -> list[Any]:
    try:
        return [d for d in yaml.safe_load_all(text) if d is not None]
    except yaml.YAMLError:
        return []


def read_platform(root: Path, catalog: Catalog, exclude: Iterable[str] = ()) -> tuple[Counter, set[str]]:
    """Read CI/CD, infrastructure as code, Kubernetes and containers. Returns the assets read by
    technology, and the files read (so they are not taken for business files)."""
    from ._yaml import load_yaml

    r = _Reader(root, catalog)
    files = _files(root, exclude)
    tf = [p for p in files if p.suffix == ".tf"]
    if tf:
        r.terraform(tf)
    bicep = [p for p in files if p.suffix == ".bicep"]
    if bicep:
        r.bicep(bicep)
    for path in files:
        rel, name, suffix = r.rel(path), path.name.lower(), path.suffix.lower()
        if path.stat().st_size > 2_000_000:
            continue
        if name == "dockerfile" or name.startswith("dockerfile.") or name.endswith(".dockerfile"):
            r.dockerfile(path)
        elif name == "jenkinsfile":
            text = path.read_text(encoding="utf-8", errors="replace")
            r.pipeline(path, "Jenkins", None, text)
        elif suffix in (".yml", ".yaml"):
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            if "{{" in text and "/templates/" in f"/{rel}" and _in_chart(path, root):
                continue  # Helm templates: counted with their chart
            if name in ("databricks.yml", "databricks.yaml", "bundle.yml"):
                data = load_yaml(path)
                if isinstance(data, dict) and ("bundle" in data or "resources" in data):
                    r.bundle(path, data)
                    continue
            if name == "chart.yaml":
                data = load_yaml(path)
                if isinstance(data, dict) and data.get("name"):
                    r.helm(path, data)
                continue
            docs = _yaml_docs(text)
            if not docs:
                continue
            k8s = [d for d in docs if isinstance(d, dict) and isinstance(d.get("apiVersion"), str) and d.get("kind")]
            if k8s:
                r.kubernetes(path, k8s)
                continue
            data = docs[0]
            if isinstance(data, dict) and isinstance(data.get("services"), dict) and (
                    "compose" in name or any(isinstance(s, dict) and ("image" in s or "build" in s)
                                             for s in data["services"].values())):
                r.compose(path, load_yaml(path) or data)
                continue
            if kind := _ci_kind(rel, data):
                r.pipeline(path, kind, data, text)
        elif suffix == ".json":
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                continue
            if not isinstance(data, dict):
                continue
            head = text[:600].lower()
            if "deploymenttemplate" in head and isinstance(data.get("resources"), list):
                r.arm(path, data)
            elif "deploymentparameters" in head or name == "arm-template-parameters-definition.json":
                r.claimed.add(rel)  # parameters of a template: configuration, not business metadata
            elif r.data_factory(path, data) or r.databricks_job(path, data):
                r.claimed.add(rel)
    r.link_kubernetes()
    r.link_data_pipelines()
    r.link_pipelines()
    return r.counts, r.claimed


def summary(catalog: Catalog) -> dict[str, Any]:
    """The platform by category and technology, and the pipelines with what they deploy: for the
    discovery agent and the architecture view."""
    assets = catalog.of_kind(AssetKind.platform)
    return {
        "assets": len(assets),
        "by_category": dict(Counter(a.properties.get("category", "other") for a in assets).most_common()),
        "by_technology": dict(Counter(a.properties.get("technology") for a in assets).most_common()),
        "pipelines": [{"name": a.name, "file": a.properties.get("file"), "technology": a.properties.get("technology"),
                       "action": a.properties.get("action", "deploys"),
                       "triggers": a.properties.get("triggers", []), "tools": a.properties.get("tools", []),
                       a.properties.get("action", "deploys"): len(catalog.edges_from(a.id, EdgeKind.deploys))}
                      for a in assets if a.properties.get("category") == "cicd"],
    }
