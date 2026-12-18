# Technology icons

Built by `scripts/build_tech_icons.py` from the publishers' packages, unchanged (no crop, rotation, distortion
or recolouring, except Simple Icons' monochrome SVGs, which get the brand colour from Simple Icons' own data).

| Folder | Source | Terms |
| --- | --- | --- |
| `azure/` | Azure Architecture Icons V25, https://learn.microsoft.com/azure/architecture/icons/ | Microsoft terms of use: an icon only represents its Azure service, is shown with the service's full name, and is not modified |
| `aws/` | AWS Architecture Icons (Icon-package 07/31/2026), https://aws.amazon.com/architecture/icons/ | AWS terms for architecture diagrams |
| `gcp/` | Google Cloud icons (core products, categories), https://cloud.google.com/icons | Google terms for architecture diagrams |
| `brand/` | Simple Icons 16.39.0, https://simpleicons.org | CC0 (per-icon license data in `index.json` where given); the logos remain trademarks of their owners |

Keystone shows each icon with the name of the service it stands for. Brands absent from these sets
(dbt, Microsoft Fabric, Purview, Tableau, OpenAI...) are drawn as a lettered tile, not with a borrowed logo.
