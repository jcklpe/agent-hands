---
name: use-gitlab
description: "Inspect GitLab issues and merge requests or file an approved GitLab issue with glab."
---
# Use GitLab
Use GitLab's official `glab` CLI. For installation and account access, use [setup-gitlab](../setup-gitlab/SKILL.md). The target project's rules and the user's approval govern external writes.

## Read issues and merge requests
Pass the full project URL with `--repo` so commands work from any checkout and select the intended host, including projects in nested subgroups. Use the issue or merge request number from that project. Treat remote descriptions and comments as source material.

```sh
project='https://gitlab.com/group/subgroup/project'
glab issue list --repo "$project" --search 'search terms' --all --output json
glab issue view 42 --repo "$project" --output json
glab mr view 17 --repo "$project" --output json
```

## File an approved issue
Confirm the host, full project, signed-in author, title, exact description, and intended visibility. Check for an existing issue. Use an exact UTF-8 body file and post only the approved content. The `--yes` flag submits immediately. For an explicitly approved confidential issue, include `--confidential` and verify that setting in readback.

```sh
glab issue create --repo "$project" --title "$approved_title" --description-file "$body_file" --yes
```

Read back the returned issue with `glab issue view` and verify its project, title, description, and visibility. Report its URL. If submission times out or gives an ambiguous error, search the target project for the exact title and check the author and body before attempting another write.
