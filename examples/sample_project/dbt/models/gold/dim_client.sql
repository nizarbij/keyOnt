{{ config(materialized='table') }}
select m.client_golden_id, s.segment, s.region, s.birth_date, s.onboarding_date
from {{ ref('core_client_master') }} m
join {{ source('core_banking', 'clients') }} s using (client_golden_id)
left join {{ ref("crm_customer") }} c using (client_golden_id)
