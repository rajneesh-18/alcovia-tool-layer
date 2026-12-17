"""The rules a reschedule must pass. Each refusal says what would fix it."""

import re
from datetime import datetime, time, timedelta

from .errors import INVALID_REQUEST, NEEDS_CLARIFICATION, ToolError
from .store import IST

# Published policy. A test checks these against the FAQ text.
MIN_NOTICE = timedelta(hours=12)  # F017 (supersedes F002)
MAX_PER_MONTH = 3  # F017
BREAK_START, BREAK_END = (12, 30), (1, 3)  # F016, inclusive (month, day)

# Our own guard rails against am/pm, timezone and year slips. Not in the FAQs.
DAY_START, DAY_END = time(8, 0), time(22, 0)
MAX_AHEAD = timedelta(days=90)

DATE_ONLY = re.compile(r"\d{4}-\d{2}-\d{2}")
DATE_TIME = re.compile(
    r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d{1,6})?)?(Z|[+-]\d{2}:\d{2})?"
)


def parse_new_start(value):
    """ISO datetime to IST. No offset means IST, the timezone in meta.json."""
    value = value.strip()
    if DATE_ONLY.fullmatch(value):
        raise ToolError(NEEDS_CLARIFICATION, "A date was given without a time. Ask the user what time they want.")
    try:
        if not DATE_TIME.fullmatch(value):
            raise ValueError
        parsed = datetime.fromisoformat(value).replace(microsecond=0)
        return parsed.replace(tzinfo=IST) if parsed.tzinfo is None else parsed.astimezone(IST)
    except (ValueError, OverflowError):
        raise ToolError(
            INVALID_REQUEST,
            "new_datetime must be a real ISO 8601 date and time, e.g. 2026-12-28T17:30:00+05:30.",
        ) from None


def check_reschedule(store, session, new_start):
    """Raise ToolError unless moving `session` to `new_start` is allowed."""
    _check_movable(session, store.now)
    _check_new_time(session, new_start, store.now)
    _check_clashes(store, session, new_start)
    _check_monthly_limit(store, session["student_id"])


def _refuse(message):
    raise ToolError(INVALID_REQUEST, message + " The session was not moved.")


def _check_movable(session, now):
    if session["status"] != "scheduled":
        _refuse(f"This session is {session['status']}, so it cannot be rescheduled.")
    if session["start"] <= now:
        _refuse("This session's start time has already passed.")
    if session["start"] - now < MIN_NOTICE:
        _refuse("This session starts in less than 12 hours; rescheduling needs at least 12 hours' notice.")


def _check_new_time(session, new_start, now):
    new_end = new_start + timedelta(minutes=session["duration_min"])
    if new_start == session["start"]:
        _refuse("The session is already at this time.")
    if new_start <= now:
        _refuse(f"The new time is in the past (it is now {now.isoformat()}).")
    if new_start - now < MIN_NOTICE:
        _refuse("The new time is less than 12 hours away; choose a later one.")
    if new_start - now > MAX_AHEAD:
        _refuse("The new time is more than 90 days away; check the date with the user.")
    day = (new_start.month, new_start.day)
    if day >= BREAK_START or day <= BREAK_END:
        _refuse("There are no sessions during the winter break, 30 December to 3 January.")
    if new_start.time() < DAY_START or new_end.date() != new_start.date() or new_end.time() > DAY_END:
        _refuse(
            f"The new time is {new_start:%H:%M} IST; sessions must fall between 08:00 and "
            "22:00 IST. Check am/pm and timezone with the user."
        )


def _check_clashes(store, session, new_start):
    new_end = new_start + timedelta(minutes=session["duration_min"])
    for other in store.sessions.values():
        if other is session or other["status"] != "scheduled":
            continue
        other_end = other["start"] + timedelta(minutes=other["duration_min"])
        if new_start >= other_end or new_end <= other["start"]:
            continue
        if other["student_id"] == session["student_id"]:
            _refuse("The student already has another session at that time.")
        if other["mentor_id"] == session["mentor_id"]:
            # Say no more than this: the other booking belongs to another family.
            _refuse("The mentor is not available at that time; choose another.")


def _check_monthly_limit(store, student_id):
    month = store.now.strftime("%Y-%m")
    used = sum(
        action["tool"] == "reschedule_session"
        and action["student_id"] == student_id
        and action["at"].startswith(month)
        for action in store.actions
    )
    if used >= MAX_PER_MONTH:
        _refuse("This student has used all 3 reschedules for this month. Offer escalate_to_coach instead.")
