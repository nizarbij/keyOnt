"""Regenerate tests/fixtures/realworld: patterns met in public dbt projects (jaffle-shop, cal-itp).

Run: python tests/fixtures/make_realworld.py. The files are small hand-written equivalents, not copies.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "realworld"

FILES = {
    "semantic_new/dbt_project.yml": """name: shop
model-paths: ["models"]
models:
  shop:
    marts:
      +schema: marts
""",
    "semantic_new/models/marts/orders.sql": "select * from {{ ref('order_items') }}\n",
    "semantic_new/models/marts/order_items.sql": "select 1\n",
    "semantic_new/models/marts/locations.sql": "select 1\n",
    "semantic_new/models/marts/metricflow_time_spine.sql": "select 1\n",
    "semantic_new/models/marts/orders.yml": """models:
  - name: orders
    semantic_model: {enabled: true}
    columns:
      - name: order_id
        data_tests: [unique, not_null]
        entity: {type: primary, name: order_id}
      - name: location_id
        entity: {type: foreign, name: location}
      - name: order_total
        dimension: {type: categorical, name: order_total_dim}
      - name: customer_order_number
        dimension: {type: categorical}
    metrics:
      - name: order_total
        label: Order Total
        type: simple
        agg: sum
      - name: large_orders
        label: Large Orders
        type: simple
        agg: sum
        expr: 1
        filter: |
          {{ Dimension('order_id__order_total_dim') }} >= 20
      - name: new_customer_orders
        label: New Customers
        type: simple
        agg: sum
        expr: 1
        filter: "{{ Dimension('order_id__customer_order_number') }} = 1"
  - name: metricflow_time_spine
    columns:
      - name: date_day
        data_tests: [unique]
""",
    "semantic_new/models/marts/order_items.yml": """models:
  - name: order_items
    columns:
      - name: order_item_id
        data_tests: [unique, not_null]
        entity: {type: primary, name: order_item}
      - name: order_id
        entity: {type: foreign, name: order_id}
      - name: product_price
      - name: is_food_item
    metrics:
      - name: revenue
        type: simple
        agg: sum
        expr: product_price
      - name: food_revenue
        type: simple
        agg: sum
        expr: "case when is_food_item then product_price else 0 end"
      - name: median_revenue
        type: simple
        agg: median
        expr: product_price

metrics:
  - name: food_revenue_pct
    label: Food Revenue %
    type: ratio
    numerator: food_revenue
    denominator: revenue
  - name: revenue_growth_mom
    type: derived
    expr: (current_revenue - revenue_prev_month) * 100 / revenue_prev_month
    input_metrics:
      - name: revenue
        alias: current_revenue
      - name: revenue
        offset_window: 1 month
        alias: revenue_prev_month
  - name: revenue_doubled
    type: derived
    expr: revenue * 2
    input_metrics:
      - name: revenue
  - name: cumulative_revenue
    type: cumulative
    input_metric: revenue
""",
    "semantic_new/models/marts/locations.yml": """models:
  - name: locations
    columns:
      - name: location_id
        data_tests: [unique, not_null]
        entity: {type: primary, name: location}
      - name: location_name
""",
    "semantic_legacy/dbt_project.yml": "name: legacy\nmodel-paths: [\"models\"]\n",
    "semantic_legacy/models/fct_payments.sql": "select 1\n",
    "semantic_legacy/models/payments.yml": """semantic_models:
  - name: payments
    model: ref('fct_payments')
    entities:
      - {name: payment, type: primary, expr: payment_id}
    dimensions:
      - {name: method, type: categorical, expr: payment_method}
    measures:
      - {name: amount_total, agg: sum, expr: amount}
      - {name: payment_count, agg: count, expr: payment_id}
      - {name: card_flag, agg: sum_boolean, expr: is_card}

metrics:
  - name: total_amount
    type: simple
    type_params: {measure: amount_total}
  - name: card_payments
    type: simple
    type_params: {measure: card_flag}
  - name: avg_payment
    type: ratio
    type_params: {numerator: amount_total, denominator: payment_count}
  - name: gift_amount
    type: simple
    type_params:
      measure: {name: amount_total, filter: "{{ Dimension('payment__method') }} = 'gift'"}
""",
    "warehouse/dbt_project.yml": """name: transit
model-paths: ["models"]
vars:
  GOOGLE_CLOUD_PROJECT: transit-prod
models:
  transit:
    staging:
      +schema: staging
    mart:
      gtfs:
        +schema: mart_gtfs
      transit_database:
        +schema: mart_transit_database
""",
    "warehouse/models/staging/gtfs/stg_routes.sql": "select * from {{ source('airtable', 'routes') }}\n",
    "warehouse/models/staging/_sources.yml": """sources:
  - name: airtable
    database: "{{ env_var('GOOGLE_CLOUD_PROJECT', var('google_cloud_project')) }}"
    schema: external_airtable
    tables:
      - name: routes
        description: '{{ doc("airtable_routes") }}'
  - name: unresolved
    database: "{{ target.database }}"
    tables:
      - name: things
""",
    "warehouse/models/docs/gtfs docs.md": """{% docs airtable_routes %}
Routes as maintained by the transit team in Airtable.
{% enddocs %}

{% docs route_key %}Surrogate key of a route.{% enddocs %}
""",
    "warehouse/models/mart/gtfs/dim_routes.sql": "select * from {{ ref('stg_routes') }}\n",
    "warehouse/models/mart/gtfs/fct_trips.sql": "select 1\n",
    "warehouse/models/mart/gtfs/fct_daily_service_summary.sql": "select 1\n",
    "warehouse/models/mart/gtfs/fct_ridership_by_mode.sql": "select 1\n",
    "warehouse/models/mart/transit_database/dim_contracts.sql": "select 1\n",
    "warehouse/models/mart/transit_database/dim_services.sql": "select 1\n",
    "warehouse/models/mart/transit_database/bridge_contracts_x_services.sql": "select 1\n",
    "warehouse/models/staging/gtfs/_stg.yml": """models:
  - name: stg_routes
    columns:
      - name: route_id
        data_tests: [unique]
  - just_a_string_not_a_model
  - name: broken
    columns: 7
""",
    "warehouse/models/mart/gtfs/_gtfs.yml": """models:
  - name: dim_routes
    description: One row per route.
    columns:
      - name: key
        description: "{{ doc('route_key') }}"
        data_tests: [unique]
      - name: route_id
  - name: fct_trips
    columns:
      - name: trip_key
      - name: route_id
        data_tests:
          - relationships:
              arguments: {to: ref('stg_routes'), field: route_id}
      - name: service_date
        data_tests:
          - dbt_utils.accepted_range:
              arguments:
                min_value: "DATE'2021-04-16'"
                max_value: "DATE'2030-01-01'"
  - name: fct_daily_service_summary
    columns:
      - name: service_date
      - name: n_trips
  - name: fct_ridership_by_mode
    data_tests:
      - dbt_utils.unique_combination_of_columns:
          arguments:
            combination_of_columns: [mode, period]
    columns:
      - name: mode
      - name: period
      - name: riders
""",
    "warehouse/models/mart/transit_database/_tdb.yml": """models:
  - name: dim_contracts
    columns:
      - name: key
        data_tests: [unique, not_null]
  - name: dim_services
    columns:
      - name: key
        data_tests: [unique, not_null]
  - name: bridge_contracts_x_services
    columns:
      - name: contract_key
        data_tests:
          - relationships: {to: ref('dim_contracts'), field: key}
      - name: service_key
        data_tests:
          - relationships: {to: ref('dim_services'), field: key}
""",
}


def main() -> None:
    for rel, text in FILES.items():
        path = ROOT / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
