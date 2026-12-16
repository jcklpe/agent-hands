---
name: setup-gitlab
description: "Install glab, set up or repair GitLab browser OAuth, verify the account and OS keyring, and install optional Agent Hands skill links."
---
# Setup GitLab
Use GitLab's official `glab` CLI. Keep this setup skill beside [use-gitlab](../use-gitlab/SKILL.md).

## Setup and account access
1. Run `glab --version` and `glab auth status --hostname HOST` for the intended host. Preserve working authentication. If the CLI is missing and setup is authorized, use the [official installation guide](https://gitlab.com/gitlab-org/cli#installation).
2. If sign-in is needed, start the OAuth flow with the user present. On GitLab.com, run `glab auth login --hostname gitlab.com --web --git-protocol https --container-registry-domains gitlab.com,gitlab.com:443,registry.gitlab.com`. The user signs in and approves the request in their browser. Decline the optional Git credential-helper setup unless the user asked for it. For another host, follow [GitLab's authentication guide](https://docs.gitlab.com/cli/authentication/).
3. Confirm the intended account and check `glab config get use_keyring --host HOST`. Keep OAuth credentials in the OS keyring. If secure storage is unavailable, report the setup gap. Keep tokens out of command output, chat, the checkout, and Infisical for this OAuth setup. Confirm live access with an authorized read.

## Optional global discovery
Use the [shared link procedure](../setup-agent-hands/references/global-skill-links.md) when the user asks to make both GitLab skills available in a supported client. From the collection root, preview with:

```sh
python3 setup-gitlab/scripts/link-skills.py --client codex
```

Apply the reviewed selection with `--execute` after client installation is authorized. Report CLI readiness, live account access, and client links separately.
