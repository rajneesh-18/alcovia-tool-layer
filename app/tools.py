"""The eight tools. Each takes (store, caller, args) with args already validated.

Responses are built field by field from an allow-list, never by copying a row,
so private columns (internal_note, phone, logged_by) cannot slip out.
"""

import re
from datetime import date

from . import faq_search
from .access import get_session, get_student, visible_faqs
from .errors import INVALID_REQUEST, NOT_FOUND, ToolError
from .scheduling import check_reschedule, parse_new_start


def list_students(store, caller, args):
    students = [store.students[sid] for sid in sorted(caller.student_ids)]
    wanted = _name_words(args.get("name", ""))
    if wanted:
        students = [s for s in students if _name_matches(wanted, s["name"])]
    elif "name" in args:
        raise ToolError(INVALID_REQUEST, "name must contain letters.")
    fields = ("student_id", "name", "grade", "coach_id", "status")
    return {"students": [_pick(s, fields) for s in students]}


def get_roadmap(store, caller, args):
    student_id = get_student(store, caller, args["student_id"])["student_id"]
    roadmap = store.roadmaps.get(student_id)
    if roadmap is None:
        raise ToolError(NOT_FOUND, "This student does not have a roadmap yet. Say so; do not invent goals.")
    data = {
        "student_id": student_id,
        "updated_at": roadmap["updated_at"],
        "goals": [
            {
                "goal_id": goal["goal_id"],
                "title": goal["title"],
                "milestones": [
                    _pick(m, ("milestone_id", "title", "status", "due_date")) for m in goal["milestones"]
                ],
            }
            for goal in roadmap["goals"]
        ],
    }
    warnings = _newer_mentions(store, roadmap)
    if warnings:
        data["warnings"] = warnings
    return data


def list_sessions(store, caller, args):
    student_id = get_student(store, caller, args["student_id"])["student_id"]
    status = args.get("status")
    sessions = [
        s for s in store.sessions.values()
        if s["student_id"] == student_id and (status is None or _timing(s, store.now) == status)
    ]
    sessions.sort(key=lambda s: (s["start"], s["session_id"]))
    return {"sessions": [_session_view(s) for s in sessions]}


def get_progress(store, caller, args):
    student_id = get_student(store, caller, args["student_id"])["student_id"]
    first = _parse_date(args, "from", date.min)
    last = _parse_date(args, "to", date.max)
    if first > last:
        raise ToolError(INVALID_REQUEST, "'from' must not be after 'to'.")
    logs = [log for log in store.progress_logs if log["student_id"] == student_id and first <= log["date"] <= last]
    logs.sort(key=lambda log: (log["date"], log["log_id"]))
    return {"entries": [_log_view(log) for log in logs]}


def search_faqs(store, caller, args):
    results = faq_search.search(visible_faqs(store, caller), args["query"])
    return {"results": [_pick(faq, ("faq_id", "question", "answer", "updated_at")) for faq in results]}


def reschedule_session(store, caller, args):
    session = get_session(store, caller, args["session_id"])
    new_start = parse_new_start(args["new_datetime"])
    check_reschedule(store, session, new_start)
    store.record_action("reschedule_session", caller, {
        "session_id": session["session_id"],
        "student_id": session["student_id"],
        "old_start": session["start"].isoformat(),
        "new_start": new_start.isoformat(),
    })
    session["start"] = new_start
    return {"session": _session_view(session)}


def escalate_to_coach(store, caller, args):
    student = get_student(store, caller, args["student_id"])
    task = {
        "task_id": f"T-{store.count_actions('escalate_to_coach') + 1:04d}",
        "student_id": student["student_id"],
        "coach_id": student["coach_id"],
        "reason": args["reason"].strip(),
    }
    store.record_action("escalate_to_coach", caller, {**task, "summary": args["summary"].strip()})
    return {"task": task}


def log_feedback(store, caller, args):
    student = get_student(store, caller, args["student_id"])
    feedback = {
        "feedback_id": f"FB-{store.count_actions('log_feedback') + 1:04d}",
        "student_id": student["student_id"],
    }
    store.record_action("log_feedback", caller, {**feedback, "text": args["text"].strip()})
    return {"feedback": feedback}


def _pick(row, fields):
    return {field: row[field] for field in fields}


def _session_view(session):
    return {
        **_pick(session, ("session_id", "student_id", "type", "mentor_name")),
        "start": session["start"].isoformat(),
        "duration_min": session["duration_min"],
        "status": session["status"],
        "summary": session["summary_for_family"] or None,
    }


def _log_view(log):
    return {**_pick(log, ("log_id", "student_id", "text")), "date": log["date"].isoformat()}


def _timing(session, now):
    """Decided by the clock: the sheet still says 'scheduled' for some past sessions."""
    if session["status"] == "cancelled":
        return None
    return "past" if session["start"] <= now else "upcoming"


def _newer_mentions(store, roadmap):
    """Progress entries newer than the roadmap that name one of its milestones.

    We do not decide which record is right; we show the model both.
    """
    updated_at = date.fromisoformat(roadmap["updated_at"])
    return [
        {
            "milestone_id": milestone["milestone_id"],
            "message": "A progress entry newer than this roadmap mentions this milestone. If they "
                       "disagree, tell the user both and that the coach should confirm.",
            "progress_entry": _log_view(log),
        }
        for goal in roadmap["goals"]
        for milestone in goal["milestones"]
        for log in store.progress_logs
        if log["student_id"] == roadmap["student_id"]
        and log["date"] > updated_at
        and milestone["title"].casefold() in log["text"].casefold()
    ]


def _name_words(name):
    return re.sub(r"['’]", "", name).casefold().replace("-", " ").split()


def _name_matches(wanted, name):
    """Every word asked for must start some word of the name."""
    return all(any(part.startswith(word) for part in _name_words(name)) for word in wanted)


def _parse_date(args, key, default):
    if key not in args:
        return default
    value = args[key].strip()
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError
        return date.fromisoformat(value)
    except ValueError:
        raise ToolError(INVALID_REQUEST, f"'{key}' must be a real date written YYYY-MM-DD.") from None
