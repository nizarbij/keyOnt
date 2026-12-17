select product_id, product_type from {{ source('core_banking', 'products') }}
