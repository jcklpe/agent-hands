---
name: setup-zoho-books
description: "Connect an authorized Zoho Books organization to Agent Hands using a Self Client OAuth grant for narrowly scoped Finance access."
---

# Setup Zoho Books
Use the [shared credential store](../setup-credentials/SKILL.md) and its locked uv environment. Open a Self Client in the [Zoho API Console](https://api-console.zoho.com/) in the Books organization's data center. Generate a fresh authorization code for the chosen access mode.

| Mode | Zoho scopes |
| --- | --- |
| Banking reads with a known organization ID | `ZohoBooks.banking.READ` |
| Finance reads and organization discovery via `--finance` | `ZohoBooks.settings.READ,ZohoBooks.banking.READ,ZohoBooks.accountants.READ` |
| Finance reads and bookkeeping authorization via `--bookkeeping` | `ZohoBooks.settings.READ,ZohoBooks.banking.READ,ZohoBooks.banking.CREATE,ZohoBooks.banking.UPDATE,ZohoBooks.accountants.READ,ZohoBooks.accountants.CREATE` |

If the client ID, client secret, and authorization code are already in Infisical, pass their lookup names. Use the Books organization name to discover its ID in Finance and bookkeeping modes.

```sh
uv run --project setup-credentials --locked python -B setup-zoho-books/scripts/zoho_books_api.py example --region us --bookkeeping --organization-name "Example Organization" --client-id-key EXAMPLE_ZOHO_CLIENT_ID --client-secret-key EXAMPLE_ZOHO_CLIENT_SECRET --grant-code-key EXAMPLE_ZOHO_GRANT_CODE
```

Use `--organization-id` to identify the organization by ID. Private transient files are also supported through `--client-id-file`, `--client-secret-file`, and `--grant-code-file`. Keep all grant and client values out of chat, command arguments, exports, and logs.

Setup exchanges the code, verifies access using reads, and saves the refresh token and account binding under `ZOHO_BOOKS_<ALIAS>_OAUTH`. It retains lookup names when the client credentials already live in the shared store. It refuses to replace an existing alias. Use [Zoho Books](../use-zoho-books/SKILL.md) for operational reads. A bookkeeping grant requires an independently approved ledger operation and a command that implements that operation.

[Self Client OAuth](https://www.zoho.com/accounts/protocol/oauth/self-client/authorization-code-flow.html) · [Zoho Books API](https://www.zoho.com/books/api/v3/oauth/)
