"""Build the only vault data allowed to leave the trusted process."""

import hashlib
import hmac
from uuid import UUID

from psono_api import Refused


ENTRY_TYPES = frozenset({
    "website_password", "application_password", "note", "credit_card",
    "environment_variables", "ssh_own_key", "totp", "bookmark",
})


def node_handle(handle_key, node):
    return hmac.new(handle_key, str(UUID(node["id"])).encode(), hashlib.sha256).hexdigest()[:32]


def entries_in(folder):
    return [
        item for item in folder.get("items", [])
        if not item.get("deleted") and "share_id" not in item and "secret_id" in item
    ]


def folders_in(folder):
    return [child for child in folder.get("folders", []) if not child.get("deleted") and "share_id" not in child]


def project(tree, handle_key, labels):
    rows = {}
    seen = set()

    def add(node, kind, parent):
        node_id = str(UUID(node["id"]))
        if node_id in seen:
            raise Refused("Psono returned duplicate vault node identifiers.")
        seen.add(node_id)
        handle = node_handle(handle_key, node)
        row = {"handle": handle, "kind": kind, "parent": parent}
        title = node.get("name")
        if isinstance(title, str) and title in labels:
            row["label"] = labels[title]
        rows[handle] = row
        return handle

    def visit(node, parent):
        for folder in folders_in(node):
            visit(folder, add(folder, "folder", parent))
        for item in entries_in(node):
            kind = item.get("type")
            add(item, kind if isinstance(kind, str) and kind in ENTRY_TYPES else "entry", parent)

    visit(tree, "root")
    return rows


def preview(rows, item, destination):
    entry = rows.get(item)
    folder = rows.get(destination)
    if entry is None or entry["kind"] == "folder":
        raise Refused("Choose an entry handle from the current inventory.")
    if destination != "root" and (folder is None or folder["kind"] != "folder"):
        raise Refused("Choose a folder handle from the current inventory or root.")
    if entry["parent"] == destination:
        raise Refused("The entry is already in that folder.")
    return {
        "operation": "move-entry", "preview": True, "item": item,
        "from": entry["parent"], "to": destination,
    }


def relocate(tree, handle_key, plan):
    """Change only the location of the existing entry in this share tree."""
    containers = {"root": tree}
    pending = [tree]
    while pending:
        children = folders_in(pending.pop())
        for child in children:
            containers[node_handle(handle_key, child)] = child
        pending.extend(children)

    source = containers[plan["from"]]
    destination = containers[plan["to"]]
    matches = [item for item in entries_in(source) if node_handle(handle_key, item) == plan["item"]]
    if len(matches) != 1:
        raise Refused("The entry no longer has one location. Refresh inventory and preview again.")
    entry = matches[0]
    # The vendor derives location fields in the client; an unexpected stored path is ambiguous.
    if "path" in entry or "parent_datastore_id" in entry or "parent_share_id" in entry:
        raise Refused("The entry contains unexpected stored location fields. Use the Psono UI for this move.")
    destination.setdefault("items", []).append(entry)
    source["items"].remove(entry)
