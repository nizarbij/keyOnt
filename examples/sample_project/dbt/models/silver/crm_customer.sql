select id as crm_id, client_golden_id, lower(email) as email
from {{ source('crm', 'customers') }}
