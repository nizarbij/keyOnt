select branch_id, region from {{ source('core_banking', 'branches') }}
