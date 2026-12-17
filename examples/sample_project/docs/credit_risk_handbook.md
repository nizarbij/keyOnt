# Credit risk handbook (fictional)

Caisse Horizon retail lending, analytics team. Owner: Head of credit risk analytics.

## Delinquency

A loan is delinquent when a scheduled payment is more than 30 days past due. Delinquency 30+ is
reported monthly on the outstanding balance, never on the number of loans, so that large mortgages
weigh more than small credit lines. Written-off loans leave the population the month they are written off.

## Customers

A customer is a person or a business holding at least one account with the bank, identified by the
golden client id from the master data platform. Joint account holders are separate customers.

## Branches

Each account is managed by exactly one branch. When a branch closes, its accounts are transferred
to the nearest branch of the same region; history keeps the original branch for reporting.

## Délinquance (français)

Un prêt est en retard lorsqu'un paiement prévu est en souffrance depuis plus de 30 jours. Le taux de
retard 30 jours+ se calcule sur le solde, jamais sur le nombre de prêts.
