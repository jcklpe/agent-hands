---
name: use-plaid
description: "List linked Plaid Items and account masks, or read posted transactions for one account and date range."
---

# Use Plaid
Use a connection from [Setup Plaid](../setup-plaid/SKILL.md). From the Agent Hands root, run:

```sh
uv run --project setup-credentials --locked python -B use-plaid/scripts/plaid_read.py items
uv run --project setup-credentials --locked python -B use-plaid/scripts/plaid_read.py accounts --plaid-item ITEM_ID
uv run --project setup-credentials --locked python -B use-plaid/scripts/plaid_read.py transactions \
  --plaid-item ITEM_ID --plaid-account ACCOUNT_ID --account-last-four 1234 --start 2026-01-01 --end 2026-01-31
```

Set `--plaid-environment`, `--plaid-client-id-key` and `--plaid-secret-key` before the subcommand to override production and the default Infisical lookup names. Use `items` and `accounts` to confirm the exact IDs and mask. The CLI paginates the selected Item and returns only posted activity for the chosen account. Positive amounts increase the account balance. Transaction dates and amounts reflect Plaid's latest available data. Check against the bank statement for a completed reconciliation.

Keep live results private. For a read-only comparison and candidate import payload, use [Zoho Books](../use-zoho-books/SKILL.md#compare-plaid-transactions).
