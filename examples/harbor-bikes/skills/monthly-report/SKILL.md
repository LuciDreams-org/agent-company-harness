---
name: monthly-report
description: Build the monthly cash and margin report from the read-only export scripts.
---

# Monthly report

1. Run `<company folder>/scripts/export-sales.sh` and `<company folder>/scripts/export-costs.sh`. Both only read.
2. Margin per shop comes from the weekly margin job's files in `<company folder>/exports/margins/`.
3. Last month's numbers are in last month's `report.json`, saved in `<company folder>/reports/`. If it is
   missing, write "prior month missing" instead of the comparison. The finance lead saves each accepted
   report there as `reports/<YYYY-MM>.json`; the agent never writes into `reports/`.
4. Report cash in, cash out, net cash, margin per shop, and the three biggest changes from last month, each
   with the reason the data shows, or "no reason in the data".
5. Every number names its source file.
6. Write `report.md` and `report.json`. Make no payment and change no record.
