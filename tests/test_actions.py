"""Rule 3: actions are real. Now is Monday 21 December 2026, 10:00 IST."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from app import scheduling
from app.store import Store

from .support import DATA, ServiceTest, raw


class RescheduleTest(ServiceTest):
    def move(self, caller, session, new):
        return self.ok(caller, "reschedule_session", session_id=session, new_datetime=new)["session"]

    def refuse(self, caller, session, new, code="invalid_request"):
        """A refusal must also leave the log and the session untouched."""
        before = self.actions()
        start = self.server.store.sessions[session]["start"]
        message = self.refused(code, caller, "reschedule_session", session_id=session, new_datetime=new)
        self.assertEqual(self.actions(), before)
        self.assertEqual(self.server.store.sessions[session]["start"], start)
        return message


class AllowedMoves(RescheduleTest):
    def test_teen_parent_and_coach_can_move_and_everyone_sees_it(self):
        for caller, hour in (("ST014", 9), ("P014", 10), ("C02", 11)):
            new = f"2026-12-28T{hour:02d}:00:00+05:30"
            self.move(caller, "S005", new)
            for reader in ("ST014", "P014", "C02"):
                sessions = self.ok(reader, "list_sessions", student_id="ST014", status="upcoming")["sessions"]
                self.assertEqual([s["start"] for s in sessions if s["session_id"] == "S005"], [new])

    def test_moved_session_is_re_sorted(self):
        self.move("P014", "S005", "2026-12-24T10:00:00+05:30")
        sessions = self.ok("P014", "list_sessions", student_id="ST014", status="upcoming")["sessions"]
        self.assertEqual([s["session_id"] for s in sessions], ["S005", "S067"])

    def test_time_formats(self):
        for new, expected in (("2026-12-28T12:00:00Z", "2026-12-28T17:30:00+05:30"),
                              ("2026-12-28T16:00", "2026-12-28T16:00:00+05:30")):
            self.assertEqual(self.move("P014", "S005", new)["start"], expected)

    def test_back_to_back_is_not_a_clash(self):
        self.move("P001", "S001", "2026-12-26T16:45:00+05:30")  # S002, same mentor, ends 16:45

    def test_moving_away_frees_the_slot(self):
        self.refuse("P001", "S001", "2026-12-26T16:00:00+05:30")
        self.move("P004", "S002", "2026-12-27T10:00:00+05:30")
        self.move("P001", "S001", "2026-12-26T16:00:00+05:30")

    def test_session_booked_inside_the_break_can_be_moved_out(self):
        self.move("P015", "S068", "2027-01-04T18:30:00+05:30")


class RefusedMoves(RescheduleTest):
    def test_less_than_12_hours_notice(self):
        self.refuse("P008", "S007", "2026-12-28T10:00:00+05:30")  # starts 11:30 IST today, stored as 06:00Z

    def test_cancelled_completed_and_stale_scheduled_sessions(self):
        for caller, session in (("P005", "S009"), ("P001", "S013"), ("P002", "S006")):
            self.refuse(caller, session, "2026-12-28T10:00:00+05:30")

    def test_bad_new_times(self):
        for reason, new in {
            "past": "2026-12-20T17:00:00+05:30",
            "too soon": "2026-12-21T18:00:00+05:30",
            "same time": "2026-12-29T16:30:00+05:30",
            "same time in UTC": "2026-12-29T11:00:00Z",
            "break, first day": "2026-12-30T10:00:00+05:30",
            "break, last day": "2027-01-03T18:00:00+05:30",
            "break, only once converted to IST": "2026-12-29T20:30:00Z",
            "3 am": "2026-12-28T03:00:00+05:30",
            "ends too late": "2026-12-28T21:30:00+05:30",
            "wrong year": "2036-12-28T17:30:00+05:30",
        }.items():
            with self.subTest(reason=reason):
                self.refuse("P014", "S005", new)

    def test_unusable_datetimes(self):
        for new in ("next Thursday 5pm", "2026-02-30T10:00:00+05:30", "28/12/2026 17:30", "0001-01-01T00:00:00+05:30",
                    "2026-12-28T25:00:00+05:30"):
            self.refuse("P014", "S005", new)

    def test_date_without_a_time_asks_instead_of_guessing(self):
        self.refuse("P014", "S005", "2026-12-28", code="needs_clarification")

    def test_student_clash(self):
        # Different mentors, so only the student's own calendar can stop this.
        self.refuse("P004", "S003", "2026-12-24T17:30:00+05:30")

    def test_mentor_clash(self):
        self.refuse("P001", "S001", "2026-12-26T15:30:00+05:30")

    def test_fourth_move_in_a_month(self):
        self.refuse("P014", "S005", "2026-12-20T10:00:00+05:30")  # refusals do not use up the allowance
        for hour in (9, 10, 11):
            self.move("P014", "S005", f"2026-12-28T{hour:02d}:00:00+05:30")
        for caller in ("P014", "ST014", "C02"):  # per student, whoever asks
            self.refuse(caller, "S067", "2026-12-28T15:00:00+05:30")
        self.move("P001", "S001", "2026-12-28T15:00:00+05:30")  # other students are unaffected

    def test_exactly_12_hours_is_enough(self):
        now = datetime.fromisoformat(raw("meta")["now"])
        session = {"status": "scheduled", "start": now + timedelta(hours=12)}
        scheduling._check_movable(session, now)

    def test_simultaneous_requests_for_one_slot_book_it_once(self):
        slot = "2026-12-28T12:00:00+05:30"  # S001 and S002 share a mentor
        with ThreadPoolExecutor() as pool:
            jobs = [pool.submit(self.call, caller, "reschedule_session", session_id=sid, new_datetime=slot)
                    for caller, sid in (("P001", "S001"), ("P004", "S002"))]
        self.assertEqual(sorted(job.result()["ok"] for job in jobs), [False, True])


class OtherActions(ServiceTest):
    def test_escalation_goes_to_the_students_own_coach(self):
        # One parent, two children, two different coaches.
        for student, coach in (("ST005", "C01"), ("ST006", "C02")):
            task = self.ok("P004", "escalate_to_coach", student_id=student, reason="r", summary="s")["task"]
            self.assertEqual(task["coach_id"], coach)

    def test_coach_cannot_be_chosen_by_the_caller(self):
        self.refused("invalid_request", "P004", "escalate_to_coach",
                     student_id="ST005", reason="r", summary="s", coach_id="C03")

    def test_blank_text_is_refused_and_not_logged(self):
        self.refused("invalid_request", "P001", "escalate_to_coach", student_id="ST001", reason=" ", summary="s")
        self.refused("invalid_request", "P001", "escalate_to_coach", student_id="ST001", reason="r")
        self.refused("invalid_request", "P001", "log_feedback", student_id="ST001", text="\n")
        self.refused("invalid_request", "P001", "log_feedback", student_id="ST001", text="x" * 2001)
        self.assertEqual(self.actions(), [])

    def test_ids_are_unique(self):
        ids = {self.ok("P001", "log_feedback", student_id="ST001", text="t")["feedback"]["feedback_id"]
               for _ in range(5)}
        self.assertEqual(len(ids), 5)


class LogAndReset(ServiceTest):
    def three_actions(self):
        self.ok("P014", "reschedule_session", session_id="S005", new_datetime="2026-12-28T17:30:00+05:30")
        self.ok("P014", "escalate_to_coach", student_id="ST014", reason="r", summary="का\nsecond line")
        self.ok("ST014", "log_feedback", student_id="ST014", text="t")

    def test_one_line_per_success_with_who_and_what(self):
        self.three_actions()
        self.ok("P014", "list_students")  # reads are not logged
        reschedule, escalation, feedback = self.actions()
        self.assertEqual((reschedule["caller_id"], reschedule["old_start"], reschedule["new_start"]),
                         ("P014", "2026-12-29T16:30:00+05:30", "2026-12-28T17:30:00+05:30"))
        self.assertEqual(escalation["summary"], "का\nsecond line")
        self.assertEqual((feedback["role"], feedback["text"]), ("teen", "t"))

    def test_reset_restores_everything(self):
        before = self.ok("P014", "list_sessions", student_id="ST014")
        self.three_actions()
        self.assertEqual(self.http("POST", "/reset")[0], 200)
        self.assertEqual(self.actions(), [])
        self.assertEqual(self.ok("P014", "list_sessions", student_id="ST014"), before)

    def test_restart_keeps_earlier_actions(self):
        self.three_actions()
        restarted = Store(DATA, self.log_path)
        self.assertEqual(restarted.sessions["S005"]["start"].isoformat(), "2026-12-28T17:30:00+05:30")
        self.assertEqual(len(restarted.actions), 3)

    def test_unusual_unicode_survives_logging_and_restart(self):
        for text in ("line\u2028separator", "\ud800 lone surrogate", "🎉 बहुत अच्छा"):
            self.ok("P001", "escalate_to_coach", student_id="ST001", reason=text, summary=text)
        self.assertEqual(len(Store(DATA, self.log_path).actions), 3)


class PolicyMatchesFaqs(unittest.TestCase):
    def test_constants_agree_with_the_published_text(self):
        answers = {f["faq_id"]: f["answer"] for f in raw("faqs")}
        self.assertEqual(scheduling.MIN_NOTICE, timedelta(hours=12))
        self.assertIn("at least 12 hours' notice", answers["F017"])
        self.assertIn(f"up to {scheduling.MAX_PER_MONTH} sessions a month", answers["F017"])
        self.assertEqual((scheduling.BREAK_START, scheduling.BREAK_END), ((12, 30), (1, 3)))
        self.assertIn("30 December to 3 January", answers["F016"])


if __name__ == "__main__":
    unittest.main()
