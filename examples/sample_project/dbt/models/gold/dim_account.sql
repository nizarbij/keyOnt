select account_id, owner_client_id as primary_owner_id, product_id, branch_id, balance, status
from {{ source('core_banking', 'accounts') }}
