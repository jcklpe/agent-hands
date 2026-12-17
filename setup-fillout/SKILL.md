---
name: setup-fillout
description: "Set up the Fillout API key for read-only form inspection and submission-count checks."
---

# Setup Fillout
Set up the [shared credentials store](../setup-credentials/SKILL.md). When authorized by the account owner, obtain the API key from [Fillout Developer settings](https://build.fillout.com/home/settings/developer). Store it privately as `FILLOUT_<ALIAS>_API_KEY`, using upper-case letters and underscores in the lookup name. An alias such as `example-team` uses `FILLOUT_EXAMPLE_TEAM_API_KEY`.

```sh
uv run --project setup-credentials --locked python -B setup-credentials/scripts/credentials.py check FILLOUT_EXAMPLE_TEAM_API_KEY
```

If it is missing, use `prompt` with the same lookup name. Use [Fillout](../use-fillout/SKILL.md) to verify the authorized workspace lists its forms.
