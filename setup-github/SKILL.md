---
name: setup-github
description: "Install selected GitHub capabilities, establish or repair account access, choose existing profiles, and diagnose configuration or authentication. Owns the shared provider runtime used by the selected use skills."
---
# Setup GitHub
Select one or more use skills and keep this setup folder as their sibling. Its [account-access reference](references/account-access.md) describes shared provider support. Each capability runs with only this provider dependency; unrelated services and the other GitHub domains are optional. Bash 3.2+, gh, jq, and Python 3.11+ rendering are required. macOS offline execution is verified; fresh Linux/WSL onboarding is not yet verified, and native Windows needs a Bash-compatible environment.

1. Inspect existing tools and account settings. Install missing gh/jq through the appropriate package manager within setup authorization. For missing uv, follow [official installation](https://docs.astral.sh/uv/getting-started/installation/); uv can provision compatible Python. Preserve existing toolchains.
2. Run the selected `scripts/github --help` with Bash. Each use skill has its own uv manifest/lock with no third-party Python packages. `GITHUB_PYTHON` may select a compatible existing interpreter instead.
3. Preserve existing gh authentication. If absent and setup is authorized, follow [gh auth login](https://cli.github.com/manual/gh_auth_login) and let the user complete consent on each machine; gh keeps its own token in the OS credential store, so nothing goes to the shared [credentials store](../setup-credentials/SKILL.md). Do not broaden grants, switch accounts, or acquire credentials merely because a read is denied. Auth status is not permission to write.
4. Aliases are optional for exact issue/PR/Discussion/Projects operations: pass `OWNER/REPO` and the selected command's project selectors. Configured exports still use aliases. For aliases, verify ignores and copy the tailored JSON example only if the real file is absent. Set exact owner/repository/project selections privately. No personal repository list is built in.
5. Run the provider's local `check`, then authorized account/read verification. Do not create an issue or move a project item as a setup test. Report runtime readiness, live access, and client skill discovery separately.

Do not push, create repositories, or change a project's automation as part of onboarding. Existing private snapshot/index destinations remain consumer choices.

## Account access and shared runtime
Read [account access and provider support](references/account-access.md) for configuration, account selection, initial authorization, reconnection and diagnosis. Journal operations also require Git with `rev-parse --path-format` and `worktree list --porcelain` support, including ignore/tracked-file checks for an explicit state directory. This setup skill owns the provider scripts, examples and tests that the selected use skills load. Automatic refresh, where supported, stays in that runtime; normal operations do not require rerunning setup or granting broader access. Keep credential establishment separate from permission for each service action, and preserve existing user approval within its stated scope.

For issue/PR/Projects collaboration, read the [collaboration runtime contract](references/collaboration.md): effective actor/host guards, structured previews, fingerprint-bound execution, private repository-scoped recovery state and truthful partial/uncertain outcomes. Configure an optional `GITHUB_EXPECTED_ACTOR` or pass `--actor` per operation. The use skills own supported operations; setup does not create shared records or choose a project's collaboration policy. Projects provisioning and lifecycle-ID handoff are described in the [Projects reference](../use-github-projects/references/collaboration.md); native workflow settings and view grouping/sorting retain explicit manual checks. Operations require the documented current server schema/API; unsupported older servers refuse rather than changing routes or grants.

Collaboration recovery defaults to `~/.agent-hands/github/HOST_OWNER_REPO/`, shared across checkouts and worktrees. Existing legacy journals require the explicit migration in the runtime contract. An explicit inside-checkout `--state-dir` must still be ignored and untracked; do not create an empty replacement journal to bypass uncertain operations.

## Optional global discovery
Ask whether this selected capability should be available globally and which supported local clients (Codex, Claude Code, or both) should receive it. Preserve an already stated choice; do not re-ask for granted installation scope. Select only the requested capabilities with repeated `--skill`; omission is refused for this service. Read the [shared link procedure](../setup-agent-hands/references/global-skill-links.md), inspect existing destinations, and use this owner's entrypoint from the checkout root:
```sh
python3 setup-github/scripts/link-skills.py --client codex --skill use-github-issues
```
This previews only; add `--execute` for the authorized selection. The optional linker requires Python 3.9+ without external packages and keeps provider runtimes separate. Correct links are unchanged; conflicting user files/links are preserved. An explicit previous checkout permits recoverable repair as described in the shared procedure. Verify filesystem targets and fresh client discovery separately; links do not grant account access or operation permission.

## Private settings storage
Defaults use `~/.agent-hands/github-settings/config/`, with real settings untracked and synthetic examples beside this skill. Follow [private settings selection and explicit migration](../setup-agent-hands/references/private-settings.md) before moving a working installation. Existing overrides and sign-ins are preserved; unresolved records must not be expired. Storage selection requires Python 3.9+ and the collection’s dependency-free shared helper, independently of the service transport runtime.
