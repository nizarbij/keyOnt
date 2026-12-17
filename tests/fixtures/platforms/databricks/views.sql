CREATE OR REPLACE VIEW main.sem.customer_metrics
WITH METRICS
LANGUAGE YAML
AS $$
version: 1.1
source: main.tpch.customer
fields:
  - {name: Segment, expr: c_mktsegment}
measures:
  - {name: Customers, expr: COUNT(DISTINCT c_custkey)}
$$;
