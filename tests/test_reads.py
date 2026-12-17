"""Rule 2: correct answers from messy data, and no guesses."""

import json
import unittest
from datetime import datetime

from .support import ServiceTest, raw


class SampleCalls(ServiceTest):
    def test_every_published_example(self):
        for sample in raw("sample_calls"):
            with self.subTest(tool=sample["tool"]):
                self.http("POST", "/reset")
                _, response = self.http("POST", f"/tools/{sample['tool']}", json.dumps(sample["request"]))
                self.assertEqual(response, sample["response"])


class Students(ServiceTest):
    def names(self, caller, name):
        return [s["name"] for s in self.ok(caller, "list_students", name=name)["students"]]

    def test_ambiguous_first_name_returns_both(self):
        self.assertEqual(self.names("C02", "aarav"), ["Aarav Mehta", "Aarav Khanna"])

    def test_untidy_name_is_cleaned_and_findable(self):
        self.assertEqual(self.names("C02", " AARAV  khanna "), ["Aarav Khanna"])

    def test_apostrophe_is_optional(self):
        for name in ("D'Souza", "D’Souza", "dsouza"):
            self.assertEqual(self.names("P014", name), ["Kiara D'Souza"])

    def test_match_is_on_word_starts(self):
        self.assertEqual(self.names("C01", "ara"), [])  # not T-ara

    def test_paused_status_is_shown(self):
        self.assertEqual(self.ok("P013", "list_students")["students"][0]["status"], "paused")


class Roadmaps(ServiceTest):
    def test_new_student_without_a_roadmap(self):
        self.refused("not_found", "P015", "get_roadmap", student_id="ST015")

    def test_contradicting_progress_entry_is_surfaced(self):
        # Roadmap (1 Dec) says the prototype is done; the coach wrote on 18 Dec that it is not.
        data = self.ok("P002", "get_roadmap", student_id="ST002")
        self.assertEqual(len(data["warnings"]), 1)
        self.assertEqual(data["warnings"][0]["milestone_id"], "ST002-G1-M2")
        self.assertEqual(data["warnings"][0]["progress_entry"]["log_id"], "L057")

    def test_other_roadmaps_match_the_file_with_no_warnings(self):
        coach_of = {s["student_id"]: s["coach_id"] for s in raw("students")}
        for roadmap in raw("roadmaps"):
            if roadmap["student_id"] != "ST002":
                sid = roadmap["student_id"]
                self.assertEqual(self.ok(coach_of[sid], "get_roadmap", student_id=sid), roadmap)


class Sessions(ServiceTest):
    def ids(self, caller, student, **args):
        return [s["session_id"] for s in self.ok(caller, "list_sessions", student_id=student, **args)["sessions"]]

    def test_past_session_still_marked_scheduled_is_not_upcoming(self):
        self.assertEqual(self.ids("P002", "ST002", status="upcoming"), ["S020"])
        self.assertIn("S006", self.ids("P002", "ST002", status="past"))

    def test_cancelled_session_is_not_upcoming_but_is_in_the_full_list(self):
        self.assertEqual(self.ids("P005", "ST004", status="upcoming"), ["S028"])
        self.assertNotIn("S009", self.ids("P005", "ST004", status="past"))
        self.assertIn("S009", self.ids("P005", "ST004"))

    def test_utc_times_are_shown_in_ist_and_compared_correctly(self):
        # 06:00Z is 11:30 IST: later today, although "06:00" looks earlier than now (10:00).
        first = self.ok("ST007", "list_sessions", student_id="ST007", status="upcoming")["sessions"][0]
        self.assertEqual((first["session_id"], first["start"]), ("S007", "2026-12-21T11:30:00+05:30"))
        self.assertEqual(self.ids("ST010", "ST010", status="past")[-1], "S008")

    def test_duplicate_row_is_returned_once(self):
        self.assertEqual(self.ids("P012", "ST012").count("S057"), 1)

    def test_missing_summary_is_null(self):
        sessions = self.ok("P009", "list_sessions", student_id="ST009")["sessions"]
        self.assertIsNone(next(s for s in sessions if s["session_id"] == "S011")["summary"])

    def test_sorted_by_time(self):
        for student in raw("students"):
            sessions = self.ok(student["coach_id"], "list_sessions", student_id=student["student_id"])["sessions"]
            starts = [datetime.fromisoformat(s["start"]) for s in sessions]
            self.assertEqual(starts, sorted(starts))

    def test_unknown_status_is_not_ignored(self):
        self.refused("invalid_request", "P001", "list_sessions", student_id="ST001", status="cancelled")


class Progress(ServiceTest):
    def ids(self, caller, student, **args):
        return [e["log_id"] for e in self.ok(caller, "get_progress", student_id=student, **args)["entries"]]

    def test_day_first_dates_are_read_correctly_and_returned_as_iso(self):
        self.assertEqual(self.ids("P004", "ST006", **{"from": "2026-12-07", "to": "2026-12-07"}), ["L023"])
        self.assertEqual(self.ids("P011", "ST011", **{"from": "2026-11-09", "to": "2026-11-09"}), ["L042"])
        dates = [e["date"] for e in self.ok("P002", "get_progress", student_id="ST002")["entries"]]
        self.assertEqual(dates, ["2026-11-16", "2026-11-22", "2026-12-07", "2026-12-17", "2026-12-18"])

    def test_entry_with_lowercase_student_id_is_not_lost(self):
        self.assertEqual(self.ids("P003", "ST003"), ["L010", "L009", "L011", "L012"])

    def test_open_ended_ranges(self):
        self.assertEqual(self.ids("P012", "ST012", **{"from": "2026-12-10"}), ["L047", "L048"])
        self.assertEqual(self.ids("P012", "ST012", to="2026-12-05"), ["L045", "L046"])

    def test_nothing_logged_is_an_empty_list(self):
        self.assertEqual(self.ids("P015", "ST015"), [])

    def test_bad_ranges(self):
        for args in ({"from": "2026-12-10", "to": "2026-12-01"}, {"from": "07/12/2026"}, {"to": "2026-02-30"},
                     {"from": "last week"}, {"from": ""}):
            self.refused("invalid_request", "P012", "get_progress", student_id="ST012", **args)


class Faqs(ServiceTest):
    def ids(self, query, caller="P001"):
        return [r["faq_id"] for r in self.ok(caller, "search_faqs", query=query)["results"]]

    def test_each_question_finds_its_own_current_entry(self):
        for faq in raw("faqs"):
            if faq["faq_id"] not in ("F002", "F003"):
                self.assertEqual(self.ids(faq["question"], "C01")[0], faq["faq_id"])

    def test_paraphrases(self):
        for query, expected in {
            "can I get my money back": "F018",
            "how much notice do I need to move a session": "F017",
            "can we shift Thursday's session": "F017",
            "I want to switch mentors": "F010",
            "can I pay in instalments": "F014",
            "do we get anything off for my daughter's brother? a sibling discount?": "F015",
            "how long can we pause the program": "F011",
            "are there classes over the new year": "F016",
            "who can see my data": "F019",
        }.items():
            with self.subTest(query=query):
                self.assertEqual(self.ids(query)[:1], [expected])

    def test_superseded_policies_never_appear(self):
        for caller in ("P001", "ST001", "C01"):
            for query in ("reschedule session", "24 hours notice reschedule", "refund policy", "refund within 30 days"):
                self.assertFalse(set(self.ids(query, caller)) & {"F002", "F003"})

    def test_uncovered_topics_return_nothing(self):
        for query in ("what is the programme fee", "how much does the programme cost", "do you offer scholarships",
                      "is there a hostel", "how do I cancel a session", "what is the weather today", "???"):
            with self.subTest(query=query):
                self.assertEqual(self.ids(query), [])


class BadRequests(ServiceTest):
    def test_unknown_ids(self):
        self.refused("not_found", "P001", "get_roadmap", student_id="ST999")
        self.refused("not_found", "P001", "reschedule_session", session_id="S999",
                     new_datetime="2026-12-28T17:30:00+05:30")

    def test_ids_are_accepted_in_any_case(self):
        self.assertEqual(self.ok("P001", "get_roadmap", student_id=" st001 ")["student_id"], "ST001")

    def test_missing_wrong_type_and_unknown_arguments(self):
        self.refused("invalid_request", "P004", "get_roadmap")
        self.refused("invalid_request", "P001", "get_roadmap", student_id=1)
        self.refused("invalid_request", "P001", "get_roadmap", student_id=["ST001"])
        self.refused("invalid_request", "P001", "list_sessions", student_id="ST001", include_internal_notes="yes")
        self.refused("invalid_request", "P001", "search_faqs", query="   ")

    def test_null_optional_argument_means_omitted(self):
        self.assertEqual(len(self.ok("P004", "list_students", name=None)["students"]), 2)

    def test_malformed_bodies_do_not_crash_the_service(self):
        for body in ("", "{not json", "[]", "null", b"\xff", '{"caller_id":"P001","role":"parent","args":[]}'):
            _, response = self.http("POST", "/tools/list_students", body)
            self.assertEqual(response["error"]["code"], "invalid_request", body)

    def test_unknown_tool(self):
        self.refused("not_found", "P001", "delete_student", student_id="ST001")


class Catalogue(ServiceTest):
    def test_lists_eight_described_tools(self):
        _, tools = self.http("GET", "/tools")
        self.assertEqual([t["name"] for t in tools], [s["tool"] for s in raw("sample_calls")])
        for tool in tools:
            self.assertTrue(tool["description"])
            self.assertEqual(tool["input_schema"]["type"], "object")
            self.assertTrue(all(p["description"] for p in tool["input_schema"]["properties"].values()))


if __name__ == "__main__":
    unittest.main()
