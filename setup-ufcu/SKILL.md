---
name: setup-ufcu
description: "Prepare a dedicated Chrome profile and complete the account owner's UFCU Online Banking sign-in for Agent Hands exports."
---

# Setup UFCU
Install `uv` and Google Chrome on macOS or Linux. Use a local, owner-only profile for UFCU. Run from the Agent Hands root and complete UFCU sign-in and MFA in the browser window:

```sh
uv run --locked --script use-ufcu/scripts/ufcu.py example --sign-in
```

The profile lives at `~/.agent-hands/ufcu/PROFILE/chrome/`, or beneath `AGENT_HANDS_STATE_DIR` when set. The tool accepts no passwords or MFA codes. When Chrome closes, UFCU may require fresh authentication. Run an export with `--interactive` to sign in and download during the same session.

Use [UFCU exports](../use-ufcu/SKILL.md) with an authorized account, an explicit date range and a private destination. [UFCU Online Banking terms](https://ufcu.org/docs/default-source/legal/onlinebankingtermsofuse.pdf)
