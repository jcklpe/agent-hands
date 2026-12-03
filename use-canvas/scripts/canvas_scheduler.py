"""Read only the account's upcoming Canvas Scheduler bookings."""
from datetime import datetime

from canvas_auth import CanvasError, id_string

APPOINTMENT_GROUPS = "/api/v1/appointment_groups"


def objects(raw, field):
    if not isinstance(raw, list) or any(not isinstance(item, dict) for item in raw):
        raise CanvasError("malformed", f"Canvas returned invalid Scheduler {field}")
    return raw


def text(raw, field):
    value = raw.get(field)
    if value is not None and not isinstance(value, str):
        raise CanvasError("malformed", f"Canvas returned invalid Scheduler {field}")
    return value


def timestamp(raw, field):
    value = text(raw, field)
    try:
        parsed = datetime.fromisoformat(value) if value else None
    except ValueError:
        parsed = None
    if parsed is None or parsed.utcoffset() is None:
        raise CanvasError("malformed", f"Canvas returned invalid Scheduler {field}")
    return parsed


def scheduler(reader, course_id):
    if course_id not in reader.client.account.courses:
        raise CanvasError("config_invalid", "Requested course is not in this account's explicit course selection")
    context = f"course_{course_id}"
    page = reader.client.paginate(APPOINTMENT_GROUPS, {
        "scope": "reservable", "context_codes[]": [context], "include[]": ["appointments"],
    })
    groups, seen, unknown = [], set(), 0
    for raw in objects(page.items, "appointment groups"):
        contexts = raw.get("context_codes")
        if not isinstance(contexts, list) or context not in contexts:
            raise CanvasError("malformed", "Canvas returned a Scheduler group outside the requested course")
        group_id = id_string(raw.get("id"))
        if group_id in seen:
            raise CanvasError("malformed", "Canvas returned a duplicate Scheduler group")
        seen.add(group_id)
        if raw.get("workflow_state") in ("pending", "deleted"):
            continue
        participant_type = text(raw, "participant_type")
        slots, slots_seen, group_unknown = [], set(), 0
        if raw.get("appointments") is None:
            group_unknown = 1
        else:
            for slot in objects(raw["appointments"], "slots"):
                slot_id = id_string(slot.get("id"))
                if slot_id in slots_seen or id_string(slot.get("appointment_group_id")) != group_id:
                    raise CanvasError("malformed", "Canvas returned a duplicate slot or a slot for another Scheduler group")
                slots_seen.add(slot_id)
                if slot.get("workflow_state") == "deleted":
                    continue
                # Canvas computes reserved against the eligible User or Group participant.
                # reserved_times is keyed to the user and is not reliable for Group signups.
                reserved = slot.get("reserved")
                if reserved is None:
                    group_unknown += 1
                    continue
                if not isinstance(reserved, bool):
                    raise CanvasError("malformed", "Canvas returned invalid Scheduler reservation status")
                if not reserved:
                    continue
                if timestamp(slot, "end_at") <= timestamp(slot, "start_at"):
                    raise CanvasError("malformed", "Canvas returned an invalid Scheduler time range")
                slots.append({
                    "slot_id": slot_id, "start_at": slot["start_at"], "end_at": slot["end_at"],
                    "html_url": f"{reader.origin}/appointment_groups/{group_id}?event_id={slot_id}",
                })
        unknown += int(bool(group_unknown))
        slots.sort(key=lambda row: (timestamp(row, "start_at"), row["slot_id"]))
        groups.append({
            "id": group_id, "title": text(raw, "title"), "participant_type": participant_type,
            "location_name": text(raw, "location_name"), "location_address": text(raw, "location_address"),
            "bookings": slots, "coverage": "partial" if group_unknown else "complete",
        })
    return {"course_id": course_id, "appointment_groups": groups, "coverage": {
        "status": "partial" if unknown else "complete",
        "appointment_groups_with_unknown_bookings": unknown,
        "bookings": sum(len(group["bookings"]) for group in groups),
    }}


def render(value):
    lines = [f"# Canvas Scheduler: course {value['course_id']}", "Upcoming, visible appointment groups only."]
    coverage = value["coverage"]
    if coverage["status"] == "partial":
        lines.append("Canvas did not report reservation status for every visible appointment group; some bookings may be missing.")
    if not value["appointment_groups"]:
        lines.append("Canvas returned no upcoming reservable appointment groups.")
    for group in value["appointment_groups"]:
        kind = {"User": "individual", "Group": "group"}.get(group["participant_type"], "signup type unknown")
        lines.extend(["", f"## {group['title'] or group['id']} ({kind})"])
        if group["location_name"] or group["location_address"]:
            lines.append(" · ".join(filter(None, (group["location_name"], group["location_address"]))))
        for slot in group["bookings"]:
            lines.append(f"- Booked: {slot['start_at']} to {slot['end_at']} · {slot['html_url']}")
        if not group["bookings"] and group["coverage"] == "complete":
            lines.append("No upcoming booking for this account or its eligible group.")
        elif group["coverage"] == "partial":
            lines.append("Booking status is incomplete.")
    return "\n".join(lines)
