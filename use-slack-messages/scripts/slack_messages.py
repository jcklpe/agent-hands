#!/usr/bin/env python3
"""Bounded Slack messages operations; writes require --execute."""
import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "setup-slack" / "scripts"))
import slack_auth as support

def send(acct, channel, text, thread_ts):
    support.verify_identity(acct)
    sent = support.call(acct, "chat.postMessage", {"channel": channel, "text": text, "thread_ts": thread_ts}, json_body=True)
    ts = sent.get("ts")
    channel = sent.get("channel") or channel
    posted = ((sent.get("message") or {}).get("user"))
    if posted and posted != acct["user_id"]:
        raise support.SlackError(f"Posted message is attributed to {posted}, not {acct['user_id']}; check the token type")
    link = support.call(acct, "chat.getPermalink", {"channel": channel, "message_ts": ts}).get("permalink", "")
    print(f"Sent as {acct['user_id']} to {channel} at ts {ts}")
    if link:
        print(f"Permalink: {link}")


def cmd_channels(args):
    acct = support.account(args.alias)
    channels = support.paged(acct, "conversations.list", {"types": "public_channel,private_channel", "exclude_archived": "true", "limit": 200}, "channels")
    query = (args.query or "").lower()
    for ch in sorted(channels, key=lambda c: c.get("name", "")):
        if query and query not in ch.get("name", "").lower():
            continue
        member = "member" if ch.get("is_member") else "not a member"
        print(f"- #{ch.get('name')} | id: {ch.get('id')} | {'private' if ch.get('is_private') else 'public'} | {member}")
    return 0


def conversation_types(value):
    types = value.split(",")
    if not types or any(t not in ("public_channel", "private_channel", "im", "mpim") for t in types):
        raise argparse.ArgumentTypeError("types must be comma-separated public_channel,private_channel,im,mpim")
    return value


def cmd_conversations(args):
    acct = support.account(args.alias)
    support.verify_identity(acct)
    conversations = support.paged(acct, "conversations.list", {"types": args.types, "exclude_archived": "false" if args.archived else "true", "limit": 200}, "channels")
    selected = []
    for ch in conversations:
        if args.user:
            if ch.get("is_im"):
                if ch.get("user") != args.user:
                    continue
            elif ch.get("is_mpim"):
                members = support.paged(acct, "conversations.members", {"channel": ch["id"], "limit": 200}, "members")
                if args.user not in members:
                    continue
            else:
                continue
        if ch.get("is_im"):
            label = "DM with " + ch.get("user", "?")
        elif ch.get("is_mpim"):
            label = "group DM " + ch.get("name", "")
        else:
            label = "#" + ch.get("name", "?")
        selected.append(f"- {label} | id: {ch.get('id')} | archived: {bool(ch.get('is_archived'))}")
    print("Existing visible conversations; listing never opens or joins a conversation.")
    print("\n".join(selected) if selected else "No matching visible conversations.")
    return 0


def print_history_message(message):
    suffix = f" | thread: {message['thread_ts']}" if message.get("thread_ts") else ""
    if message.get("reply_count"):
        suffix += f" | replies: {message['reply_count']}"
    print(f"- [{message.get('ts')}] {message.get('user') or message.get('bot_id') or '?'}{suffix}: {message.get('text', '')}")


def cmd_history(args):
    acct = support.account(args.alias)
    support.verify_identity(acct)
    page = support.call(acct, "conversations.history", {"channel": args.channel, "limit": args.limit, "cursor": args.cursor, "oldest": args.oldest, "latest": args.latest, "inclusive": "true" if args.inclusive else "false"})
    cursor = ((page.get("response_metadata") or {}).get("next_cursor") or "").strip()
    if page.get("has_more") and not cursor:
        raise support.SlackError("conversations.history: more results reported without a cursor; narrow the time range")
    print(f"History in {args.channel}, newest first; one page, up to {args.limit} messages. Thread replies require `thread`.")
    for message in page.get("messages") or []:
        print_history_message(message)
    print(f"Next cursor: {cursor}" if cursor else "End of accessible history in the requested time range.")
    return 0


def cmd_search(args):
    if not args.query.strip():
        raise support.SlackError("search needs a nonempty query")
    acct = support.account(args.alias)
    support.verify_identity(acct)
    result = support.call(acct, "search.messages", {"query": args.query, "count": args.limit, "page": args.page, "sort": "timestamp", "sort_dir": "desc", "highlight": "false"}).get("messages") or {}
    paging = result.get("paging") or {}
    pagination = result.get("pagination") or {}
    total = result.get("total", paging.get("total", pagination.get("total_count", "unknown")))
    pages = paging.get("pages", pagination.get("page_count", "unknown"))
    print(f"Search results newest first: page {args.page} of {pages}; total {total}. Search visibility and Slack search filters apply.")
    for message in result.get("matches") or []:
        channel = message.get("channel") or {}
        print(f"Conversation: {channel.get('name', '?')} ({channel.get('id', '?')})")
        print_history_message(message)
        if message.get("permalink"):
            print(f"Permalink: {message['permalink']}")
    return 0


def search_page(value):
    value = int(value)
    if not 1 <= value <= 100:
        raise argparse.ArgumentTypeError("page must be between 1 and 100")
    return value


def cmd_permalink(args):
    acct = support.account(args.alias)
    support.verify_identity(acct)
    link = support.call(acct, "chat.getPermalink", {"channel": args.channel, "message_ts": args.ts}).get("permalink")
    if not link:
        raise support.SlackError("chat.getPermalink returned no permalink")
    print(link)
    return 0


def cmd_users(args):
    acct = support.account(args.alias)
    users = support.paged(acct, "users.list", {"limit": 200}, "members")
    query = (args.query or "").lower()
    for user in sorted(users, key=lambda u: (u.get("profile") or {}).get("real_name", "")):
        if user.get("deleted") or user.get("is_bot"):
            continue
        profile = user.get("profile") or {}
        names = " ".join(filter(None, [profile.get("real_name"), profile.get("display_name"), user.get("name")]))
        if query and query not in names.lower():
            continue
        print(f"- {profile.get('real_name') or user.get('name')} | display: {profile.get('display_name') or '-'} | id: {user.get('id')}")
    return 0


def cmd_thread(args):
    acct = support.account(args.alias)
    if args.url:
        channel, ts = support.parse_message_url(args.url)
    elif args.channel and args.ts:
        channel, ts = args.channel, args.ts
    else:
        raise support.SlackError("thread needs a message URL, or --channel ID --ts TS")
    messages = support.paged(acct, "conversations.replies", {"channel": channel, "ts": ts, "limit": 200}, "messages")
    print(f"Thread {ts} in {support.channel_label(acct, channel)}")
    for message in messages:
        print(f"- [{message.get('ts')}] {message.get('user') or message.get('bot_id') or '?'}: {message.get('text', '')}")
    return 0


def cmd_post(args):
    acct = support.account(args.alias)
    text = support.read_text(args)
    channel, thread_ts = args.channel, args.thread_ts
    if args.url:
        channel, thread_ts = support.parse_message_url(args.url)
    if not channel:
        raise support.SlackError("post needs --channel ID (or --url of a message to reply in its thread)")
    support.print_message_plan("reply" if thread_ts else "post", acct, support.channel_label(acct, channel), thread_ts, text)
    if not args.execute:
        print("DRY RUN: nothing was sent. Re-run with --execute after approval.")
        return 0
    send(acct, channel, text, thread_ts)
    return 0


def schedule_time(value):
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise argparse.ArgumentTypeError("--at needs an ISO date/time with UTC offset, e.g. 2030-01-15T08:32:00-06:00")
    if result.tzinfo is None or result.utcoffset() is None:
        raise argparse.ArgumentTypeError("--at requires an explicit UTC offset; do not rely on the computer's time zone")
    if result.microsecond:
        raise argparse.ArgumentTypeError("--at must use whole seconds")
    return result


def validate_schedule_time(at):
    post_at = int(at.timestamp())
    delay = post_at - time.time()
    if delay <= 0 or delay > 120 * 86400:
        raise support.SlackError("--at must be in the future and within 120 days; choose an explicit date/time with UTC offset")
    return post_at


def cmd_schedule(args):
    post_at = validate_schedule_time(args.at)
    if not re.fullmatch(r"[CGD][A-Z0-9]+", args.channel):
        raise support.SlackError("--channel needs a resolved Slack conversation ID (C..., G... or D...)")
    acct = support.account(args.alias)
    text = support.read_text(args)
    support.verify_identity(acct)
    support.print_message_plan("schedule", acct, support.channel_label(acct, args.channel), None, text)
    print(f"Scheduled time: {args.at.isoformat()} / {args.at.astimezone(timezone.utc).isoformat()} (post_at={post_at})")
    if not args.execute:
        print("DRY RUN: nothing was scheduled. Re-run with --execute after approval.")
        return 0
    validate_schedule_time(args.at)
    try:
        result = support.call(acct, "chat.scheduleMessage", {"channel": args.channel, "text": text, "post_at": post_at}, json_body=True)
    except support.SlackError as exc:
        raise support.SlackError(f"{exc}\nDo not retry automatically: inspect `scheduled` for this channel with the same account before retrying.") from exc
    scheduled_id = result.get("scheduled_message_id")
    print(f"Slack accepted scheduling request: id={scheduled_id}, channel={result.get('channel')}, post_at={result.get('post_at')}")
    if not scheduled_id or result.get("channel") != args.channel or str(result.get("post_at")) != str(post_at):
        raise support.SlackError("Scheduling response did not confirm the requested ID/channel/time; inspect `scheduled` before retrying. The message may already be queued.")
    print("Queued, not delivered. Use `scheduled` with the same account to verify pending content; no message permalink exists yet.")
    return 0


def cmd_scheduled(args):
    acct = support.account(args.alias)
    support.verify_identity(acct)
    messages = support.paged(acct, "chat.scheduledMessages.list", {"channel": args.channel, "limit": 100}, "scheduled_messages")
    print("Pending messages scheduled through this API token only; excludes messages scheduled in Slack's UI.")
    print(json.dumps(messages, ensure_ascii=False, indent=2))
    return 0


def cmd_dm(args):
    acct = support.account(args.alias)
    text = support.read_text(args)
    if not re.fullmatch(r"[UW][A-Z0-9]+", args.user):
        raise support.SlackError("--user needs a Slack user ID (U...); resolve names with the Slack messaging skill’s users command")
    support.print_message_plan("direct message", acct, f"DM with {support.user_label(acct, args.user)}", None, text)
    if not args.execute:
        print("DRY RUN: nothing was sent. Re-run with --execute after approval.")
        return 0
    support.verify_identity(acct)
    channel = (support.call(acct, "conversations.open", {"users": args.user}).get("channel") or {}).get("id")
    if not channel:
        raise support.SlackError("conversations.open returned no channel")
    send(acct, channel, text, None)
    return 0


def cmd_channel_membership(args):
    if not re.fullmatch(r"[CG][A-Z0-9]+", args.channel):
        raise support.SlackError("--channel needs a resolved Slack channel ID. Use the channels command.")
    if not re.fullmatch(r"[UW][A-Z0-9]+", args.user):
        raise support.SlackError("--user needs one resolved Slack user ID. Use the users command.")

    acct = support.account(args.alias)
    support.verify_identity(acct)
    if args.user == acct["user_id"]:
        raise support.SlackError("Choose another workspace member. These commands do not join or leave channels as you.")

    channel = support.call(acct, "conversations.info", {"channel": args.channel}).get("channel") or {}
    if (
        channel.get("id") != args.channel or not channel.get("name")
        or not (channel.get("is_channel") or channel.get("is_group"))
        or any(channel.get(flag) for flag in ("is_im", "is_mpim", "is_archived"))
    ):
        raise support.SlackError("Select an active public or private workspace channel using the channels command.")

    user = support.call(acct, "users.info", {"user": args.user}).get("user") or {}
    if user.get("id") != args.user or user.get("is_stranger") or user.get("team_id", acct["team_id"]) != acct["team_id"]:
        raise support.SlackError("Could not verify that user in this workspace. Resolve the exact account with the users command.")
    if channel.get("is_ext_shared") and (
        channel.get("context_team_id") != acct["team_id"] or user.get("team_id") != acct["team_id"]
    ):
        raise support.SlackError("For Slack Connect, the channel context and the user's home workspace must match the acting workspace.")

    invite = args.command == "channel-invite"
    if invite and user.get("deleted"):
        raise support.SlackError("That Slack account is deactivated. Resolve an active account with the users command.")

    members_request = {"channel": args.channel, "limit": 200}
    members = support.paged(acct, "conversations.members", members_request, "members", require_list=True)
    if acct["user_id"] not in members:
        raise support.SlackError("The acting account must already be a member of the target channel.")

    name = (user.get("profile") or {}).get("real_name") or user.get("real_name") or user.get("name") or args.user
    target = f"#{channel['name']} ({args.channel})"
    print(f"Slack {'invite' if invite else 'remove'} plan: {name} ({args.user}) in {target}")
    print(f"Account: {acct['alias']} (team {acct['team_id']}, acting as user {acct['user_id']})")
    if (args.user in members) == invite:
        print(f"No change needed. {name} is already {'a member' if invite else 'absent'}.")
        return 0
    if not args.execute:
        print("DRY RUN: no membership changed. Re-run with --execute after approval.")
        return 0

    method, user_field = ("conversations.invite", "users") if invite else ("conversations.kick", "user")
    try:
        support.call(acct, method, {"channel": args.channel, user_field: args.user}, json_body=True)
    except (support.SlackError, OSError, ValueError) as exc:
        raise support.SlackError(f"{exc}\nCheck the current channel membership before retrying.") from exc

    try:
        members = support.paged(acct, "conversations.members", members_request, "members", require_list=True)
    except (support.SlackError, OSError, ValueError) as exc:
        raise support.SlackError(f"Slack accepted the request, but membership readback failed. Inspect {target} before retrying. {exc}") from exc
    if acct["user_id"] not in members or (args.user in members) != invite:
        raise support.SlackError(f"Slack accepted the request, but membership readback did not confirm the change. Inspect {target} before retrying.")
    print(f"Verified {name} ({args.user}) {'is a member of' if invite else 'was removed from'} {target}.")
    return 0


def build_parser():
    parser = argparse.ArgumentParser(prog="slack-messages", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("accounts").set_defaults(func=support.cmd_accounts)
    p = sub.add_parser("whoami"); p.add_argument("alias"); p.set_defaults(func=support.cmd_whoami)
    p = sub.add_parser("channels"); p.add_argument("alias"); p.add_argument("query", nargs="?"); p.set_defaults(func=cmd_channels)
    p = sub.add_parser("conversations", help="list existing channels, DMs and group DMs without opening or joining")
    p.add_argument("alias"); p.add_argument("--types", type=conversation_types, default="public_channel,private_channel,im,mpim"); p.add_argument("--user", help="filter existing DMs/group DMs by verified user ID"); p.add_argument("--archived", action="store_true"); p.set_defaults(func=cmd_conversations)
    p = sub.add_parser("history", help="read one page of conversation history; use thread for replies")
    p.add_argument("alias"); p.add_argument("--channel", required=True); p.add_argument("--limit", type=support.positive_limit, default=50); p.add_argument("--cursor"); p.add_argument("--oldest"); p.add_argument("--latest"); p.add_argument("--inclusive", action="store_true"); p.set_defaults(func=cmd_history)
    p = sub.add_parser("search", help="read one page of message search; requires existing search:read scope")
    p.add_argument("alias"); p.add_argument("query"); p.add_argument("--limit", type=support.positive_limit, default=50); p.add_argument("--page", type=search_page, default=1); p.set_defaults(func=cmd_search)
    p = sub.add_parser("permalink", help="get Slack's permalink for an existing message")
    p.add_argument("alias"); p.add_argument("--channel", required=True); p.add_argument("--ts", required=True); p.set_defaults(func=cmd_permalink)
    p = sub.add_parser("users"); p.add_argument("alias"); p.add_argument("query", nargs="?"); p.set_defaults(func=cmd_users)
    p = sub.add_parser("thread"); p.add_argument("alias"); p.add_argument("url", nargs="?"); p.add_argument("--channel"); p.add_argument("--ts"); p.set_defaults(func=cmd_thread)
    for name in ("post", "reply"):
        p = sub.add_parser(name); p.add_argument("alias"); p.add_argument("--channel"); p.add_argument("--thread-ts"); p.add_argument("--url", help="message URL; replies in its thread")
        p.add_argument("--text"); p.add_argument("--text-file"); p.add_argument("--execute", action="store_true"); p.set_defaults(func=cmd_post)
    p = sub.add_parser("dm"); p.add_argument("alias"); p.add_argument("--user", required=True); p.add_argument("--text"); p.add_argument("--text-file"); p.add_argument("--execute", action="store_true"); p.set_defaults(func=cmd_dm)
    p = sub.add_parser("schedule", help="preview or schedule a message at an explicit date/time with UTC offset")
    p.add_argument("alias"); p.add_argument("--channel", required=True); p.add_argument("--at", required=True, type=schedule_time); p.add_argument("--text"); p.add_argument("--text-file"); p.add_argument("--execute", action="store_true"); p.set_defaults(func=cmd_schedule)
    p = sub.add_parser("scheduled", help="list pending API-scheduled messages visible to this token")
    p.add_argument("alias"); p.add_argument("--channel", required=True); p.set_defaults(func=cmd_scheduled)
    for command, action in (("channel-invite", "invite a user to"), ("channel-remove", "remove a user from")):
        p = sub.add_parser(command, help=f"preview or {action} an existing workspace channel")
        p.add_argument("alias")
        p.add_argument("--channel", required=True)
        p.add_argument("--user", required=True)
        p.add_argument("--execute", action="store_true")
        p.set_defaults(func=cmd_channel_membership)
    return parser


def main(argv=None, *, load_config=True):
    args = build_parser().parse_args(argv)
    try:
        if load_config:
            support.load_env()
        return args.func(args)
    except (support.SlackError, OSError) as exc:
        return support.fail(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
