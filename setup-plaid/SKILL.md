---
name: setup-plaid
description: "Install the official Plaid CLI, connect a Plaid Item through user-authorized Link, and verify credentials for Agent Hands transaction reads."
---

# Setup Plaid
Install the official `plaid` CLI on `PATH` using [Plaid's installation instructions](https://plaid.com/docs/resources/cli/). Check `PLAID_CLI_NO_TELEMETRY=1 plaid --version`. Set up the [shared credentials store](../setup-credentials/SKILL.md) and save the Plaid Dashboard client ID and environment-specific secret as `PLAID_CLIENT_ID` and `PLAID_SECRET`, or use separate lookup names for different teams. Keep credentials, linked Item IDs and bank data in private storage.

Check [Use Plaid](../use-plaid/SKILL.md) for existing Items before creating another connection. Link only when the account owner has authorized it. The owner signs in and chooses the accounts through Plaid Link. Use an update-mode Link for an existing Item that needs renewed consent. A new link consumes a connection on capped plans.

```sh
uv run --project setup-credentials --locked python -B setup-credentials/scripts/credentials.py run \
  --name PLAID_CLIENT_ID --name PLAID_SECRET -- \
  env PLAID_ENV=production PLAID_CLI_NO_TELEMETRY=1 plaid link --products transactions --additional-consented-products=
```

Plaid's native CLI keeps the linked Item and its access token in its private local configuration. Use the same CLI configuration when running the Agent Hands reader. Verify one authorized Item and its account mask with `items` and `accounts`. Use Sandbox keys with `--plaid-environment sandbox` for synthetic reads.

[Plaid CLI](https://plaid.com/docs/resources/cli/) · [Trial plan](https://support.plaid.com/hc/en-us/articles/39994173227159-What-is-the-Plaid-Trial-plan)
