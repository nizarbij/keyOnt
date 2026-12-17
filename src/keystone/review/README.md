# review

The human step. Statuses: `draft`, `certified`, `rejected`, `conflict`, `deprecated`.

- `queue(ont)`: open items, conflicts first, then by impact (golden questions and metrics that
  depend on the item), then lowest confidence.
- `set_status`: certify or reject one item; certification is blocked for conflicts, concepts
  without a definition and metrics still in DAX.
- `certify_above(ont, threshold)`: bulk-certify drafts without blockers.
- `resolve_conflict(ont, metric, pick)`: keep one definition; the others become context notes,
  so agents can explain why an old dashboard shows a different number.

CLI: `keystone review FILE [--certify ID ...] [--reject ID ...] [--certify-above X] [--resolve M --pick N]`.
