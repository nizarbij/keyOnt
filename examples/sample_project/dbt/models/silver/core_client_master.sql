select client_golden_id, sha2(sin, 256) as sin_hash
from {{ source('core_banking', 'clients') }}
