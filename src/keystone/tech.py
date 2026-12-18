"""Which technology and which service each thing discovery found is: for the icons of the 3D view.

`icon_of(...)` reads the technology, the resource type, the name and the container images, and returns an
icon key of `static/vendor/tech/index.json` ("azure:azure-databricks", "aws:amazon-s3", "brand:terraform"),
and a service label shown next to it (the cloud icons must be labelled with their service). Rules are
tried in order: the most specific service first, then the cloud, then the tool.
"""
from __future__ import annotations

import re

# (pattern on "technology | type | name | images", icon key, service label)
RULES: list[tuple[str, str, str]] = [
    # --- Azure services (Terraform azurerm_*, Bicep / ARM Microsoft.*) -------------------------------
    (r"databricks_workspace|microsoft\.databricks", "azure:azure-databricks", "Azure Databricks"),
    (r"databricks_access_connector", "azure:azure-databricks", "Azure Databricks access connector"),
    (r"synapse", "azure:azure-synapse-analytics", "Azure Synapse Analytics"),
    (r"data_?factory|microsoft\.datafactory|\| data factory", "azure:data-factories", "Azure Data Factory"),
    (r"data_lake_gen2|datalake|data_lake", "azure:data-lake-storage-gen1", "Azure Data Lake Storage"),
    (r"storage_account|microsoft\.storage", "azure:storage-accounts", "Azure Storage"),
    (r"key_?vault|microsoft\.keyvault", "azure:key-vaults", "Azure Key Vault"),
    (r"cognitive_deployment|openai", "azure:azure-openai", "Azure OpenAI"),
    (r"cognitive_account|microsoft\.cognitiveservices", "azure:cognitive-services", "Azure AI services"),
    (r"search_service|microsoft\.search", "azure:cognitive-search", "Azure AI Search"),
    (r"machine_learning|microsoft\.machinelearningservices", "azure:azure-machine-learning", "Azure Machine Learning"),
    (r"ai_foundry|aifoundry", "azure:ai-foundry", "Azure AI Foundry"),
    (r"log_analytics|operationalinsights", "azure:log-analytics-workspaces", "Log Analytics"),
    (r"application_insights|microsoft\.insights/components", "azure:application-insights", "Application Insights"),
    (r"diagnostic_setting|diagnosticsettings", "azure:diagnostics-settings", "Diagnostic settings"),
    (r"action_group|metric_alert|alert", "azure:alerts", "Azure Monitor alerts"),
    (r"azurerm_monitor|microsoft\.insights", "azure:monitor", "Azure Monitor"),
    (r"managed_grafana|microsoft\.dashboard", "azure:azure-managed-grafana", "Azure Managed Grafana"),
    (r"kubernetes_cluster|microsoft\.containerservice", "azure:kubernetes-services", "Azure Kubernetes Service"),
    (r"container_registry|microsoft\.containerregistry", "azure:container-registries", "Azure Container Registry"),
    (r"container_app", "azure:container-apps-environments", "Azure Container Apps"),
    (r"container_group|microsoft\.containerinstance", "azure:container-instances", "Azure Container Instances"),
    (r"scale_set|vmss", "azure:vm-scale-sets", "VM scale sets"),
    (r"azurerm_(?:linux_|windows_)?virtual_machine|microsoft\.compute/virtualmachines", "azure:virtual-machine", "Virtual machines"),
    (r"managed_disk|microsoft\.compute/disks", "azure:disks", "Managed disks"),
    (r"batch_account|microsoft\.batch", "azure:batch-accounts", "Azure Batch"),
    (r"function_app|microsoft\.web/sites.*function", "azure:function-apps", "Azure Functions"),
    (r"service_plan|serverfarms", "azure:app-service-plans", "App Service plans"),
    (r"app_service|web_app|microsoft\.web", "azure:app-services", "Azure App Service"),
    (r"api_management|microsoft\.apimanagement", "azure:api-management-services", "Azure API Management"),
    (r"eventhub|event_hub|microsoft\.eventhub", "azure:event-hubs", "Azure Event Hubs"),
    (r"eventgrid|event_grid", "azure:event-grid-topics", "Azure Event Grid"),
    (r"servicebus|service_bus", "azure:azure-service-bus", "Azure Service Bus"),
    (r"stream_analytics|microsoft\.streamanalytics", "azure:stream-analytics-jobs", "Azure Stream Analytics"),
    (r"kusto|data_explorer", "azure:azure-data-explorer-clusters", "Azure Data Explorer"),
    (r"hdinsight", "azure:hd-insight-clusters", "Azure HDInsight"),
    (r"logic_app|microsoft\.logic", "azure:logic-apps", "Azure Logic Apps"),
    (r"cosmosdb|cosmos_db|microsoft\.documentdb", "azure:azure-cosmos-db", "Azure Cosmos DB"),
    (r"postgresql", "azure:azure-database-postgresql-server", "Azure Database for PostgreSQL"),
    (r"mysql", "azure:azure-database-mysql-server", "Azure Database for MySQL"),
    (r"mssql_managed_instance|sql_managed_instance|managedinstances", "azure:sql-managed-instance", "Azure SQL Managed Instance"),
    (r"mssql_database|sql_database|microsoft\.sql/servers/databases", "azure:sql-database", "Azure SQL Database"),
    (r"mssql_server|sql_server|microsoft\.sql", "azure:sql-server", "Azure SQL"),
    (r"redis", "azure:cache-redis", "Azure Cache for Redis"),
    (r"analysis_services", "azure:analysis-services", "Azure Analysis Services"),
    (r"network_security_group|networksecuritygroups", "azure:network-security-groups", "Network security groups"),
    (r"web_application_firewall|waf", "azure:web-application-firewall-policies-waf", "Web Application Firewall"),
    (r"azurerm_firewall|microsoft\.network/azurefirewalls", "azure:firewalls", "Azure Firewall"),
    (r"bastion", "azure:bastions", "Azure Bastion"),
    (r"private_endpoint|privateendpoints", "azure:private-endpoints", "Private endpoints"),
    (r"private_dns|dns_zone|dnszones", "azure:dns-zones", "Azure DNS"),
    (r"public_ip", "azure:public-ip-addresses", "Public IP addresses"),
    (r"application_gateway", "azure:application-gateways", "Application Gateway"),
    (r"front_?door|cdn", "azure:front-door-and-cdn-profiles", "Azure Front Door"),
    (r"load_?balancer", "azure:load-balancers", "Load balancers"),
    (r"nat_gateway", "azure:nat", "NAT gateway"),
    (r"route_table", "azure:route-tables", "Route tables"),
    (r"azurerm_subnet|/subnets", "azure:subnet", "Subnets"),
    (r"virtual_network|virtualnetworks", "azure:virtual-networks", "Virtual networks"),
    (r"ddos", "azure:ddos-protection-plans", "DDoS protection"),
    (r"security_center|defender", "azure:microsoft-defender-for-cloud", "Microsoft Defender for Cloud"),
    (r"sentinel", "azure:azure-sentinel", "Microsoft Sentinel"),
    (r"user_assigned_identity|managedidentity", "azure:managed-identities", "Managed identities"),
    (r"role_assignment|role_definition|roleassignments|microsoft\.authorization", "azure:entra-identity-roles-and-administrators", "Azure role assignments"),
    (r"azurerm_policy|microsoft\.authorization/policy", "azure:policy", "Azure Policy"),
    (r"azuread_", "azure:entra-managed-identities", "Microsoft Entra ID"),
    (r"resource_group|microsoft\.resources", "azure:resource-groups", "Resource groups"),
    (r"subscription", "azure:subscriptions", "Subscriptions"),
    (r"power ?bi|powerbi", "azure:power-bi-embedded", "Power BI"),
    (r"azure devops|azuredevops_", "azure:azure-devops", "Azure DevOps"),
    # --- AWS ---------------------------------------------------------------------------------------
    (r"aws_s3|amazon s3|\bs3\b", "aws:amazon-simple-storage-service", "Amazon S3"),
    (r"redshift", "aws:amazon-redshift", "Amazon Redshift"),
    (r"aws_glue|\bglue\b", "aws:aws-glue", "AWS Glue"),
    (r"athena", "aws:amazon-athena", "Amazon Athena"),
    (r"aws_emr|\bemr\b", "aws:amazon-emr", "Amazon EMR"),
    (r"aws_eks|\beks\b", "aws:amazon-elastic-kubernetes-service", "Amazon EKS"),
    (r"aws_ecs|\becs\b", "aws:amazon-elastic-container-service", "Amazon ECS"),
    (r"aws_ecr", "aws:amazon-elastic-container-registry", "Amazon ECR"),
    (r"aws_lambda", "aws:aws-lambda", "AWS Lambda"),
    (r"aws_instance|aws_launch|aws_autoscaling", "aws:amazon-ec2", "Amazon EC2"),
    (r"aws_db_instance|aws_rds|aurora", "aws:amazon-rds", "Amazon RDS"),
    (r"dynamodb", "aws:amazon-dynamodb", "Amazon DynamoDB"),
    (r"kinesis", "aws:amazon-kinesis", "Amazon Kinesis"),
    (r"aws_msk", "aws:amazon-managed-streaming-for-apache-kafka", "Amazon MSK"),
    (r"aws_mwaa", "aws:amazon-managed-workflows-for-apache-airflow", "Amazon MWAA"),
    (r"sagemaker", "aws:amazon-sagemaker-ai", "Amazon SageMaker"),
    (r"bedrock", "aws:amazon-bedrock", "Amazon Bedrock"),
    (r"lakeformation|lake_formation", "aws:aws-lake-formation", "AWS Lake Formation"),
    (r"aws_kms", "aws:aws-key-management-service", "AWS KMS"),
    (r"secretsmanager", "aws:aws-secrets-manager", "AWS Secrets Manager"),
    (r"aws_iam", "aws:aws-identity-and-access-management", "AWS IAM"),
    (r"guardduty", "aws:amazon-guardduty", "Amazon GuardDuty"),
    (r"aws_wafv?2?", "aws:aws-waf", "AWS WAF"),
    (r"cloudtrail", "aws:aws-cloudtrail", "AWS CloudTrail"),
    (r"cloudwatch", "aws:amazon-cloudwatch", "Amazon CloudWatch"),
    (r"aws_vpc|aws_subnet|aws_security_group", "aws:amazon-virtual-private-cloud", "Amazon VPC"),
    (r"opensearch", "aws:amazon-opensearch-service", "Amazon OpenSearch"),
    (r"sfn_|step_functions", "aws:aws-step-functions", "AWS Step Functions"),
    (r"cloudformation", "aws:aws-cloudformation", "AWS CloudFormation"),
    # --- Google Cloud ------------------------------------------------------------------------------
    (r"bigquery", "gcp:bigquery", "BigQuery"),
    (r"google_container_cluster|\bgke\b", "gcp:gke", "Google Kubernetes Engine"),
    (r"google_cloud_run|cloud run", "gcp:cloud-run", "Cloud Run"),
    (r"google_sql|cloud sql", "gcp:cloud-sql", "Cloud SQL"),
    (r"google_spanner", "gcp:cloud-spanner", "Cloud Spanner"),
    (r"google_storage", "gcp:cloud-storage", "Cloud Storage"),
    (r"google_compute", "gcp:compute-engine", "Compute Engine"),
    (r"vertex", "gcp:vertex-ai", "Vertex AI"),
    (r"alloydb", "gcp:alloydb", "AlloyDB"),
    (r"looker", "gcp:looker", "Looker"),
    (r"google_project_iam|google_service_account", "gcp:security-identity", "Google Cloud IAM"),
    (r"cloud build|google_", "brand:googlecloud", "Google Cloud"),
    # --- Data and AI platforms, tools ----------------------------------------------------------------
    (r"unity catalog", "brand:databricks", "Unity Catalog"),
    (r"databricks", "brand:databricks", "Databricks"),
    (r"snowflake", "brand:snowflake", "Snowflake"),
    (r"kafka|confluentinc", "brand:apachekafka", "Apache Kafka"),
    (r"spark", "brand:apachespark", "Apache Spark"),
    (r"airflow", "brand:apacheairflow", "Apache Airflow"),
    (r"flink", "brand:apacheflink", "Apache Flink"),
    (r"trino", "brand:trino", "Trino"),
    (r"clickhouse", "brand:clickhouse", "ClickHouse"),
    (r"duckdb", "brand:duckdb", "DuckDB"),
    (r"postgres", "brand:postgresql", "PostgreSQL"),
    (r"mariadb", "brand:mariadb", "MariaDB"),
    (r"mysql", "brand:mysql", "MySQL"),
    (r"mongo", "brand:mongodb", "MongoDB"),
    (r"redis", "brand:redis", "Redis"),
    (r"elasticsearch", "brand:elasticsearch", "Elasticsearch"),
    (r"cassandra", "brand:apachecassandra", "Apache Cassandra"),
    (r"neo4j", "brand:neo4j", "Neo4j"),
    (r"minio", "brand:minio", "MinIO"),
    (r"grafana", "brand:grafana", "Grafana"),
    (r"prometheus|servicemonitor|podmonitor", "brand:prometheus", "Prometheus"),
    (r"kibana", "brand:kibana", "Kibana"),
    (r"opentelemetry|otel", "brand:opentelemetry", "OpenTelemetry"),
    (r"mlflow", "brand:mlflow", "MLflow"),
    (r"jupyter", "brand:jupyter", "Jupyter"),
    (r"ollama", "brand:ollama", "Ollama"),
    (r"vault", "brand:vault", "HashiCorp Vault"),
    (r"keycloak", "brand:keycloak", "Keycloak"),
    (r"istio|virtualservice|destinationrule|peerauthentication|authorizationpolicy", "brand:istio", "Istio"),
    (r"nginx", "brand:nginx", "NGINX"),
    (r"\| helm", "brand:helm", "Helm"),
    (r"\| kubernetes", "brand:kubernetes", "Kubernetes"),
    (r"docker", "brand:docker", "Docker"),
    (r"github actions", "brand:githubactions", "GitHub Actions"),
    (r"gitlab", "brand:gitlab", "GitLab CI"),
    (r"jenkins", "brand:jenkins", "Jenkins"),
    (r"terraform|\| tf", "brand:terraform", "Terraform"),
    (r"python", "brand:python", "Python"),
    # --- agents --------------------------------------------------------------------------------------
    (r"copilot", "brand:githubcopilot", "GitHub Copilot"),
    (r"claude", "brand:claude", "Claude"),
    (r"\bmcp\b", "brand:modelcontextprotocol", "Model Context Protocol"),
]
_COMPILED = [(re.compile(p, re.I), k, label) for p, k, label in RULES]
# Tables and BI models: the source discovery read them from.
SOURCES = {"dbt": ("dbt", "dbt"), "powerbi": ("azure:power-bi-embedded", "Power BI"),
           "snowflake": ("brand:snowflake", "Snowflake"), "unity_catalog": ("brand:databricks", "Unity Catalog"),
           "metric_views": ("brand:databricks", "Databricks metric views")}


def icon_of(technology: str | None = None, rtype: str | None = None, name: str | None = None,
            extra: str | None = None) -> tuple[str, str] | None:
    """(icon key, service label), or None. A key without a set ("dbt") is drawn as a lettered tile."""
    text = f"| {technology or ''} | {rtype or ''} | {name or ''} | {extra or ''}"
    for pattern, key, label in _COMPILED:
        if pattern.search(text):
            return key, label
    return None


def icon_of_source(sources: list[str], table_id: str = "") -> tuple[str, str] | None:
    if table_id.startswith("table:powerbi."):
        return SOURCES["powerbi"]
    for s in sources:
        if s in SOURCES:
            return SOURCES[s]
    return None
