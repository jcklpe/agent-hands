---
name: setup-zoho-books
description: "Connect an authorized Zoho Books organization to Agent Hands using a Self Client OAuth grant for read-only banking and reconciliation access."
---

# Setup Zoho Books
Use the [shared credential store](../setup-credentials/SKILL.md) and its locked uv environment. The user signs into the [Zoho API Console](https://api-console.zoho.com/) in the same data center as their Books organization and creates or opens a Self Client. In Generate Code, use exactly `ZohoBooks.banking.READ`, select Zoho Books and the intended organization when prompted, and choose an expiration that allows immediate exchange. Find the numeric organization ID in the Books application or its organization settings.

Use the private prompt to obtain a fresh grant code. Reuse client credentials already in the shared store. For a new client, obtain the client ID and secret in separate private inputs. Pass transient input file paths to the setup command and keep the values out of chat, command arguments, exports, and logs. Run from the Agent Hands root:

```sh
uv run --project setup-credentials --locked python -B setup-zoho-books/scripts/zoho_books_api.py example --region us --organization-id 123456789 --client-id-file /private/input/client-id --client-secret-file /private/input/client-secret --grant-code-file /private/input/grant-code
```

If the client ID and secret already live in the credential store, use `--client-id-key LOOKUP_NAME` and `--client-secret-key LOOKUP_NAME` in place of the two client files. The profile keeps the lookup names and refresh token. Later reads resolve the client values from those same names. Only the grant code needs a transient secret input in this mode.

The command exchanges the code, verifies a banking read for that organization, and saves the OAuth profile under `ZOHO_BOOKS_<ALIAS>_OAUTH` through the shared credential store. It refuses to replace an existing alias. End temporary input access using the prompt's normal cleanup. Use [Zoho Books](../use-zoho-books/SKILL.md) for normal reads. The OAuth client and banking scope confer access only within Zoho's actual organization and user permissions. No direct bank login, feed changes, or book edits are part of setup.

[Self Client OAuth](https://www.zoho.com/accounts/protocol/oauth/self-client/authorization-code-flow.html) · [Zoho Books API](https://www.zoho.com/books/api/v3/oauth/)
