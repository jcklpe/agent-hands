---
name: setup-eventbrite
description: Connect the local Agent Hands Eventbrite draft tools to an Eventbrite account using a private local .env file.
---
# Set up Eventbrite
Requires Python 3.9+ and the shared Agent Hands private-settings helper. macOS and Linux use POSIX permissions and receipt locks. Native Windows needs equivalent file protection and locking; WSL can use a private Linux home directory. Requests go directly to Eventbrite.

Copy the [blank example](.env.example) to `~/.agent-hands/eventbrite/config/.env`. Create the configuration directory with mode 0700 and file with mode 0600. Enter the private token from Eventbrite Account Settings → Developer Links → API Keys in that file using a local editor. Keep the value out of chat, command arguments, shell history and Git. To store several accounts, use `.env.PROFILE` and pass `--profile PROFILE`. `AGENT_HANDS_STATE_DIR` relocates the state root. An exported `EVENTBRITE_PRIVATE_TOKEN` takes precedence for the default profile only. When the default profile has no token in the environment or `.env`, the command re-runs once through the shared [credentials store](../setup-credentials/SKILL.md), which supplies `EVENTBRITE_PRIVATE_TOKEN` if it holds one. The file contains plaintext and inherits the backup policy of its location.

Run `python3 use-eventbrite/scripts/eventbrite.py whoami` and then `organizations` to confirm the acting account and select the organization by ID. [Eventbrite authentication](https://www.eventbrite.com/platform/new/api)

Optional client discovery follows the [shared linker procedure](../setup-agent-hands/references/global-skill-links.md) using `python3 setup-eventbrite/scripts/link-skills.py`. Running tools directly from the checkout requires no links.
