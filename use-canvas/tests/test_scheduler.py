import json
import unittest

from canvas_fixture import CanvasFixture, ORIGIN
from canvas_history import History
from canvas_scheduler import APPOINTMENT_GROUPS
import test_cli


def slot(slot_id, group_id, reserved):
    return {
        "id": slot_id, "appointment_group_id": group_id, "reserved": reserved,
        "start_at": "2026-11-02T12:00:00-05:00", "end_at": "2026-11-02T12:10:00-05:00",
        "available_slots": 1, "workflow_state": "locked",
    }


class SchedulerFixture(CanvasFixture):
    def __init__(self):
        super().__init__(page_size=1)
        self.groups = [
            {"id": 1, "title": "Example individual meeting", "participant_type": "User",
             "context_codes": ["course_123"], "appointments": [slot(10, 1, False), slot(11, 1, True)]},
            {"id": 2, "title": "Example group meeting", "participant_type": "Group",
             "context_codes": ["course_456", "course_123"], "reserved_times": [],
             "appointments": [slot(20, 2, True), slot(21, 2, False)]},
        ]
        self.groups[1]["appointments"][0]["reserve_comments"] = "Private comment"
        self.groups[1]["appointments"][1]["available_slots"] = 0
        self.groups[1]["appointments"][1]["child_events"] = [{"user": {"name": "Another student"}}]

    def route(self, path, params):
        if path == APPOINTMENT_GROUPS:
            assert params.get("include[]") == ["appointments"]
            assert params.get("context_codes[]") == ["course_123"]
            assert params.get("scope") == ["reservable"]
            return self.groups
        return super().route(path, params)


class SchedulerTests(unittest.TestCase):
    run_cli = test_cli.CliTest.run_cli

    def setUp(self):
        test_cli.CliTest.setUp(self)
        self.fixture = SchedulerFixture()

    def run_scheduler(self, *args, course="123"):
        return self.run_cli("scheduler", "example", "--course", course, *args)

    def test_individual_and_group_bookings_use_slot_reservation_not_availability(self):
        code, output, error = self.run_scheduler("--json")
        self.assertEqual(code, 0, error)
        result = json.loads(output)
        self.assertEqual(result["coverage"]["bookings"], 2)
        self.assertEqual(result["coverage"]["status"], "complete")
        self.assertEqual([(group["participant_type"], [s["slot_id"] for s in group["bookings"]])
                          for group in result["appointment_groups"]], [("User", ["11"]), ("Group", ["20"])])
        self.assertIn(f"{ORIGIN}/appointment_groups/2?event_id=20", output)
        self.assertNotIn("Private comment", output)
        self.assertNotIn("Another student", output)
        self.assertEqual([path for path, _ in self.fixture.sent],
                         ["/api/v1/users/self", "/api/v1/users/self/profile", APPOINTMENT_GROUPS, APPOINTMENT_GROUPS])
        rows = list(History(self.root / "history").rows())
        self.assertEqual(rows[0]["counts"], {"appointment_groups": 2, "bookings": 2})
        self.assertNotIn("Example", json.dumps(rows))

    def test_unknown_booking_status_does_not_become_no_booking(self):
        self.fixture.groups[1]["appointments"] = [slot(20, 2, None)]
        code, output, _ = self.run_scheduler()
        self.assertEqual(code, 1)
        self.assertIn("Booking status is incomplete.", output)
        self.assertNotIn("No upcoming booking", output)

    def test_empty_booking_list_is_a_known_unreserved_group(self):
        self.fixture.groups[0]["appointments"] = [slot(10, 1, False)]
        code, output, error = self.run_scheduler()
        self.assertEqual(code, 0, error)
        self.assertIn("No upcoming booking", output)

    def test_refuses_unconfigured_course_or_out_of_scope_response(self):
        self.assertEqual(self.run_scheduler(course="999")[0], 1)
        self.assertNotIn(APPOINTMENT_GROUPS, (path for path, _ in self.fixture.sent))
        self.fixture.groups[1]["context_codes"] = ["course_456"]
        code, output, error = self.run_scheduler("--json")
        self.assertEqual(code, 1)
        self.assertEqual(output, "")
        self.assertIn("outside the requested course", error)

    def test_denied_is_not_empty_success(self):
        self.fixture.failures[APPOINTMENT_GROUPS] = (403, {})
        code, output, _ = self.run_scheduler("--json")
        self.assertEqual(code, 1)
        self.assertEqual(output, "")
