---
name: setup-agent-hands
description: "Set up Agent Hands on a computer, or bring an existing computer up to date: choose which tools the user wants, prepare shared runtimes and the credentials store once, then run each selected tool's own setup skill. Safe to re-run; it checks what is already in place and fixes only what is missing. Also offers global skill discovery for supported local clients."
---

# Setup Agent Hands
This skill coordinates; it does not repeat what each tool's setup skill says. Every `setup-{tool}` skill owns its dependencies, its configuration, which keys it needs and how the user gets them. This skill decides which of them run, prepares what they share, and reports the result.

The same procedure serves a new computer and one that is already set up. Each step checks the current state first and acts only on what is missing or broken, so re-running it on an existing machine reconciles that machine. Getting or updating the Agent Hands code itself is not part of setup: a new user clones the repository, and an existing checkout updates through its owner's usual process, such as `git pull` or a parent repository's own procedure. Do not fetch, pull or switch branches as a side effect of setup.

Guide the user through each step in conversation. Tell them what is about to happen and what they need to do, such as signing in through a browser or entering a key in a hidden prompt. Do not hand them a list of instructions to carry out alone.

## 1. Choose the tools
Start with the collection's [available capability list](../README.md). Ask what the user wants to do, and match it to implemented skills, not planned names. The user may want one tool, a few or everything they used on another machine. Reuse choices already given; ask only what is missing, in short steps rather than a form. On an existing machine, offer the tools already configured there as the default selection.

Then ask which supported local agent clients they use and whether they want the selected skills linked for global discovery. Running from the checkout without links is an equal choice. Global discovery, runtime installation, account authorization and MCP registration stay separate choices.

| Service | Setup skill | Use skills |
| --- | --- | --- |
| Canvas | [setup-canvas](../setup-canvas/SKILL.md) | [use-canvas](../use-canvas/SKILL.md), [use-canvas-snapshots](../use-canvas-snapshots/SKILL.md) |
| Eventbrite | [setup-eventbrite](../setup-eventbrite/SKILL.md) | [use-eventbrite](../use-eventbrite/SKILL.md) |
| GitHub | [setup-github](../setup-github/SKILL.md) | issues, pull requests, discussions, projects |
| GitLab | [setup-gitlab](../setup-gitlab/SKILL.md) | [use-gitlab](../use-gitlab/SKILL.md) |
| Google | [setup-google-services](../setup-google-services/SKILL.md) | Gmail, Calendar, Contacts, Docs, Drive, Groups, Sheets, Slides |
| Microsoft | [setup-microsoft-services](../setup-microsoft-services/SKILL.md) | Outlook mail, calendar and contacts; Files, Excel, Planner, Forms, Word, PowerPoint |
| Odoo | [setup-odoo](../setup-odoo/SKILL.md) | [use-odoo-projects](../use-odoo-projects/SKILL.md) |
| Zoho Books | [setup-zoho-books](../setup-zoho-books/SKILL.md) | [use-zoho-books](../use-zoho-books/SKILL.md) |
| Plaid | [setup-plaid](../setup-plaid/SKILL.md) | [use-plaid](../use-plaid/SKILL.md) |
| UFCU | [setup-ufcu](../setup-ufcu/SKILL.md) | [use-ufcu](../use-ufcu/SKILL.md) |
| Fillout | [setup-fillout](../setup-fillout/SKILL.md) | [use-fillout](../use-fillout/SKILL.md) |
| Psono pilot | [setup-psono](../setup-psono/SKILL.md) | [use-psono](../use-psono/SKILL.md) |
| Penpot | [setup-penpot](../setup-penpot/SKILL.md) | [use-penpot](../use-penpot/SKILL.md) |
| Slack | [setup-slack](../setup-slack/SKILL.md) | [use-slack-messages](../use-slack-messages/SKILL.md), [use-slack-lists](../use-slack-lists/SKILL.md) |
| Trello | [setup-trello](../setup-trello/SKILL.md) | [use-trello](../use-trello/SKILL.md) |
| Workday | [setup-workday](../setup-workday/SKILL.md) | [use-workday](../use-workday/SKILL.md) |
| Transcription | [setup-transcription](../setup-transcription/SKILL.md) | [transcribe-media](../transcribe-media/SKILL.md) |
| Pencil, JASP | [setup-pencil](../setup-pencil/SKILL.md), [setup-jasp](../setup-jasp/SKILL.md) | MCP servers owned by those apps |
| Rendering | none | [render-markdown-pdf](../render-markdown-pdf/SKILL.md), [render-calendar-agenda](../render-calendar-agenda/SKILL.md) |

Within a service, select only the requested use skills plus that service's setup skill; never infer every capability from the repository being present. Cloud Word editing defaults to use-word-documents and PowerPoint editing to use-powerpoint-presentations, both with Microsoft Files and Microsoft setup. A combined calendar needs render-calendar-agenda plus the chosen calendar providers. For a client plugin or vendor MCP server, use that client's own setup rather than assuming a similarly named Agent Hands tool.

### Browser MCP for signed-in Chrome
When a task needs the user's existing signed-in Chrome profile and the current agent session exposes Browser MCP, prefer its `browser` tool for that browser interaction. Check the active session's tools for `mcp__browsermcp__browser` or the equivalent tool name shown by the client. Registration is client- or provider-specific. See the [Browser MCP setup instructions](https://browsermcp.io/install) when the user asks to configure it.

If the extension requests access, have the user approve the connection in Chrome. Use a task tab by default and reuse an existing tab when the user directs you to it. A public page title is enough for a first read-only smoke test. When Browser MCP is unavailable, follow the client's supported browser route and the service's owning skill.

## 2. Inspect the machine
Identify the operating system, shell, existing tools and existing Agent Hands configuration. Read each selected setup skill before acting, including its account-access reference when configuration or sign-in is involved. Report what is already in place before changing anything.

## 3. Shared runtime
When a selected capability declares a `pyproject.toml` and lock, use that capability's environment only. Check for uv first. If it is missing, install it with a method from [uv's installation guide](https://docs.astral.sh/uv/getting-started/installation/) within the user's setup authorization. Do not assume Python or a package manager is present; uv can provision the declared Python version without replacing system Python ([Python provisioning](https://docs.astral.sh/uv/guides/install-python/)). Never invent a manifest or claim a future capability is ready.

Inspect installer sources and side effects before running them, preserve existing toolchains, and record what was installed. Do not disable security controls or force an unsupported platform to pass.

## 4. Credentials store, once per machine
When any selected tool needs a key, set up [setup-credentials](../setup-credentials/SKILL.md) before the tool setups, following its "Set up a machine" steps. On a machine that already has it, those steps confirm the login, run `sync` so the backup holds every key and compare each tool's settings with the stored copy. Keys already stored in Infisical from another machine then need no re-entry; each tool's setup only checks its names.

## 5. Run each selected tool's setup
Run the selected setup skills one at a time, following each skill's own steps. Each one checks its existing configuration, preserves existing accounts and profiles, stores any missing key through setup-credentials, and runs its offline check. Sign-ins that stay on one machine, such as Microsoft, GitHub's `gh`, Workday's Chrome profile and Google on a machine without Infisical, are expected to need one browser sign-in per machine.

Non-secret configuration, such as account lists, aliases and selected boards or courses, lives in private files on each machine. With Infisical, step 4 pulls each selected tool's stored settings before its setup runs, so the setup finds its accounts already listed. When a tool's settings should differ on this machine, change them locally and store this machine's variant with `settings push TOOL --this-machine`. Without Infisical, ask the user whether to recreate the settings from the setup skill's examples or copy them from another machine through a channel they choose.

When global links are wanted, read [optional global skill links](references/global-skill-links.md), inspect the client's actual discovery directory, and run each selected service's `scripts/link-skills.py` with only its requested capabilities. Multi-capability services require `--skill`. Preview the exact destinations, then apply with `--execute` within the user's stated scope. Preserve existing links, expose conflicts, and use the recoverable repair procedure when an old checkout path is confirmed. This skill can link itself through [its own entrypoint](scripts/link-skills.py); it is not added to every selection automatically.

## 6. Verify and report
For each selected tool, run its help and offline checks, then one authorized read when the user agrees. Live writes need their own target and approval and are never a setup test. Report, per tool, local readiness, stored keys by name, remote account access and client discovery as separate results, and list anything left for the user, such as a browser sign-in. Do not add global links or MCP connections unless that installation was requested or already authorized.
