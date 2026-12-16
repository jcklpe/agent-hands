---
name: use-fillout
description: "Inspect Fillout forms and question metadata, or verify the presence of test submissions without printing answers. Form building and publishing use the Fillout editor."
---

# Use Fillout
Use the account alias and the existing [shared credentials store](../setup-credentials/SKILL.md). When authorized by the account owner, use Fillout's [Developer settings](https://build.fillout.com/home/settings/developer) to obtain an API key and save it through the credential store's private prompt as `FILLOUT_<ALIAS>_API_KEY`. An alias such as `example-team` uses `FILLOUT_EXAMPLE_TEAM_API_KEY`.

From the Agent Hands root, run:

```sh
uv run --project setup-credentials --locked python -B use-fillout/scripts/fillout.py example-team forms
uv run --project setup-credentials --locked python -B use-fillout/scripts/fillout.py example-team metadata FORM_ID
uv run --project setup-credentials --locked python -B use-fillout/scripts/fillout.py example-team check-submissions FORM_ID
```

For build verification, use synthetic test submissions and compare the result with the intended Airtable mapping. The API metadata identifies questions but does not verify which Airtable fields they reach or whether form access is restricted correctly. Test these in the form preview and with synthetic records before publishing. The submissions check reports counts only. Keep account keys, personal answers, and any live exports out of the checkout.

The documented [Fillout API](https://www.fillout.com/help/fillout-rest-api) can read form definitions and submissions. Use the Fillout editor to create forms, set access, connect integrations and publish. This skill exposes reads only.
