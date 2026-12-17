CREATE OR REPLACE SEMANTIC VIEW shop.core.sales_sv
  TABLES (
    o AS shop.core.orders PRIMARY KEY (order_id) WITH SYNONYMS ('sales orders') COMMENT = 'orders',
    c AS shop.core.customers PRIMARY KEY (customer_id)
  )
  RELATIONSHIPS (orders_customers AS o (customer_id) REFERENCES c)
  FACTS (o.net AS o.amount - o.discount)
  DIMENSIONS (c.customer_region AS c.region)
  METRICS (o.order_count AS COUNT(o.order_id) COMMENT = 'Number of orders')
  COMMENT = 'sales semantic view';
