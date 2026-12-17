---
name: use-ufcu
description: "Download a date-bounded UFCU Online Banking transaction CSV from a signed-in, dedicated Chrome profile. Use for repeatable bank exports and reconciliation."
---

# Use UFCU
Use the profile from [Setup UFCU](../setup-ufcu/SKILL.md). Run from the Agent Hands root. This command uses UFCU's documented Transaction History download and saves the original Spreadsheet CSV. The account label must exactly match Online Banking. Supply the last four digits of `Account number(BBAN)` from a trusted UFCU record or prior Spreadsheet export.

```sh
uv run --locked --script use-ufcu/scripts/ufcu.py example --interactive \
  --account-name 'BUSINESS CHECKING' --account-last-four 1234 \
  --start 2026-01-01 --end 2026-01-31 --out ~/Downloads/ufcu-january.csv
```

Omit `--interactive` to download headlessly while the profile's session is active. If it reports an expired or missing session, rerun with `--interactive` to sign in and download in the same window.

The command confirms the account and date range from the exported rows. If the export is empty, the portal changes, or the CSV cannot be verified, check the portal and use its manual download as needed. Choose an unused output path in an existing private directory. A successful run prints the output path, date range, and row count. The CSV contains private banking data and is written with owner-only permissions. For comparison and an optional import preview, pass the file to [reconcile-ufcu](../use-zoho-books/SKILL.md#compare-a-ufcu-export).

[UFCU transaction export instructions](https://ufcu.org/resources/faqs/digital-banking/detail/how-do-i-download-my-transaction-history) · [UFCU online banking terms](https://ufcu.org/docs/default-source/legal/onlinebankingtermsofuse.pdf)

## Offline verification
```sh
uv run --no-project --with 'playwright==1.65.1' python -B -m unittest discover -s use-ufcu/tests
```

The browser test intercepts requests to supply a simulated portal and CSV. A first live export verifies the current UI and whether the bank's session survives closing Chrome.
