select l.loan_id, l.account_id, l.outstanding_principal as balance, l.days_past_due,
       date_trunc('month', l.as_of_date) as snapshot_month
from {{ source('core_banking', 'loans') }} l
join {{ ref('dim_account') }} a on a.account_id = l.account_id
