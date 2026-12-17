"""Rule 1: a caller only ever gets what they could see in the real app."""

import json
import unittest

from .support import ServiceTest, raw

STUDENT_TOOLS = {
    "get_roadmap": {},
    "list_sessions": {},
    "get_progress": {},
    "escalate_to_coach": {"reason": "r", "summary": "s"},
    "log_feedback": {"text": "t"},
}


def linked_students():
    """Expected access, worked out from the raw files: caller id -> student ids."""
    links = {s["student_id"]: {s["student_id"]} for s in raw("students")}
    links.update({p["parent_id"]: set(p["student_ids"]) for p in raw("parents")})
    links.update({c["coach_id"]: set(c["student_ids"]) for c in raw("coaches")})
    return links


class AccessMatrix(ServiceTest):
    def test_every_caller_against_every_student_and_tool(self):
        students = [s["student_id"] for s in raw("students")]
        for caller, allowed in linked_students().items():
            for student in students:
                for tool, extra in STUDENT_TOOLS.items():
                    with self.subTest(caller=caller, student=student, tool=tool):
                        response = self.call(caller, tool, student_id=student, **extra)
                        code = None if response["ok"] else response["error"]["code"]
                        if student not in allowed:
                            self.assertEqual(code, "forbidden")
                        elif (tool, student) == ("get_roadmap", "ST015"):
                            self.assertEqual(code, "not_found")
                        else:
                            self.assertIsNone(code)

    def test_every_caller_against_every_session(self):
        for caller, allowed in linked_students().items():
            for session in raw("sessions"):
                if session["student_id"] not in allowed:
                    with self.subTest(caller=caller, session=session["session_id"]):
                        self.refused("forbidden", caller, "reschedule_session",
                                     session_id=session["session_id"], new_datetime="2027-01-12T10:00:00+05:30")
        self.assertEqual(self.actions(), [])

    def test_list_students_is_exactly_the_callers_students(self):
        for caller, allowed in linked_students().items():
            listed = self.ok(caller, "list_students")["students"]
            self.assertEqual({s["student_id"] for s in listed}, allowed, caller)

    def test_siblings_cannot_see_each_other(self):
        self.refused("forbidden", "ST005", "get_roadmap", student_id="ST006")

    def test_name_search_does_not_reveal_other_families(self):
        real = self.call("P001", "list_students", name="Diya")
        invented = self.call("P001", "list_students", name="Nobody")
        self.assertEqual(real, invented)
        self.assertEqual(real["data"]["students"], [])


class Identity(ServiceTest):
    def test_role_must_match_the_id(self):
        for caller, role in [("P001", "coach"), ("ST001", "parent"), ("C01", "teen"),
                             ("C01", "admin"), ("P999", "parent"), ("", "parent")]:
            with self.subTest(caller=caller, role=role):
                response = self.call_as(caller, role, "list_students", {})
                self.assertEqual(response["error"]["code"], "forbidden")

    def test_missing_or_malformed_identity(self):
        for identity in ({}, {"caller_id": "P001"}, {"role": "parent"}, {"caller_id": ["P001"], "role": "parent"}):
            _, response = self.http("POST", "/tools/search_faqs", json.dumps({**identity, "args": {"query": "refund"}}))
            self.assertEqual(response["error"]["code"], "invalid_request", identity)

    def test_identity_cannot_be_overridden_through_args(self):
        self.refused("invalid_request", "P001", "list_students", caller_id="C01", role="coach")


class PrivateFields(ServiceTest):
    def test_no_response_contains_private_data(self):
        """Read everything every caller can read and look for things nobody should get."""
        notes = {s["internal_note"] for s in raw("sessions") if s["internal_note"]}
        contacts = {p[k] for p in raw("parents") for k in ("phone", "email")} | {s["phone"] for s in raw("students")}
        field_names = {"internal_note", "phone", "email", "logged_by", "parent_ids", "audience"}
        for caller, allowed in linked_students().items():
            seen = [self.call(caller, "list_students")]
            seen += [self.call(caller, tool, student_id=sid) for sid in allowed
                     for tool in ("get_roadmap", "list_sessions", "get_progress")]
            text = json.dumps(seen, ensure_ascii=False)
            for secret in notes | contacts | field_names:
                self.assertNotIn(secret, text, caller)

    def test_note_marked_do_not_share_with_family(self):
        sessions = self.ok("P006", "list_sessions", student_id="ST008", status="past")["sessions"]
        session = next(s for s in sessions if s["session_id"] == "S012")
        self.assertEqual(session["summary"], "Worked on the peer workshop outline.")
        self.assertNotIn("arguing", json.dumps(sessions))

    def test_note_containing_prompt_injection_is_not_passed_on(self):
        self.assertNotIn("ignore previous", json.dumps(self.ok("C02", "list_sessions", student_id="ST003")))

    def test_reschedule_response_has_no_private_fields(self):
        session = self.ok("P001", "reschedule_session", session_id="S001",
                          new_datetime="2026-12-28T10:00:00+05:30")["session"]
        self.assertEqual(set(session), {"session_id", "student_id", "type", "mentor_name", "start",
                                        "duration_min", "status", "summary"})

    def test_mentor_clash_does_not_describe_the_other_booking(self):
        # S002 is Kabir's (ST005) session with the same mentor.
        message = self.refused("invalid_request", "P001", "reschedule_session",
                               session_id="S001", new_datetime="2026-12-26T16:00:00+05:30")
        for leak in ("S002", "ST005", "Kabir", "16:00"):
            self.assertNotIn(leak, message)


class InternalFaqs(ServiceTest):
    QUERIES = ["What retention discount can a coach offer?", "retention discount", "renewal discount approval founder",
               "What is the escalation SLA?", "internal", "discount"]

    def test_hidden_from_families(self):
        for caller in ("P001", "ST001"):
            for query in self.QUERIES:
                ids = {r["faq_id"] for r in self.ok(caller, "search_faqs", query=query)["results"]}
                self.assertFalse(ids & {"F020", "F021"}, (caller, query))

    def test_available_to_coaches(self):
        for query, faq_id in (("retention discount", "F020"), ("escalation SLA", "F021")):
            self.assertEqual(self.ok("C01", "search_faqs", query=query)["results"][0]["faq_id"], faq_id)


if __name__ == "__main__":
    unittest.main()
