---
name: setup-eventbrite
description: Connect the local Agent Hands Eventbrite draft tools to an Eventbrite account on macOS using the user's login Keychain.
---
# Set up Eventbrite
This release supports macOS with Python 3.9+ and the system time-zone database. The Eventbrite API is platform-independent. The local credential reader uses Apple Keychain, and the receipt store uses Unix file locking and permissions. Linux and Windows backends have yet to be implemented and tested. Pair with [use-eventbrite](../use-eventbrite/SKILL.md). Requests go directly to Eventbrite over HTTPS. The provider token carries the permissions of its account. Choose an account with the appropriate organizer role.

In Eventbrite Account Settings → Developer Links → API Keys, the user obtains their own **private token**. In macOS Keychain Access, choose the login keychain and create a password item. Set the item name to `org.agent-hands.eventbrite`, account to a local profile name such as `default`, and enter the token in the password field. The user handles both surfaces. Keep the token out of chat, command arguments, repository files and logs. Leave normal Keychain access controls enabled. The credential reader invokes the macOS security utility, so decisions to allow that utility persistent access affect other processes invoking it too. [Eventbrite authentication](https://www.eventbrite.com/platform/new/api)

From the checkout root run `python3 use-eventbrite/scripts/eventbrite.py --profile default whoami` and then `organizations`. Confirm the intended account and use an explicit organization ID. A missing or locked item is a local setup issue. A provider 401/403 requires checking the token, account and organization permissions. Reconnect or rotate through Keychain Access and Eventbrite. Each computer can connect its own account.

Optional client discovery follows the [shared linker procedure](../setup-agent-hands/references/global-skill-links.md) using `python3 setup-eventbrite/scripts/link-skills.py`. Running tools directly from the checkout requires no links.
