"""Who may touch what. Every tool goes through here; no tool checks access itself."""

from dataclasses import dataclass

from .errors import FORBIDDEN, INVALID_REQUEST, NOT_FOUND, ToolError
from .store import canonical_id


@dataclass(frozen=True)
class Caller:
    id: str
    role: str
    student_ids: frozenset

    @property
    def is_staff(self):
        return self.role == "coach"


def authenticate(store, caller_id, role):
    """Resolve the identity to the students it covers.

    A parent or coach link must appear on both records, so a one-sided
    (stale or mistyped) link gives no access.
    """
    if not isinstance(caller_id, str) or not isinstance(role, str):
        raise ToolError(INVALID_REQUEST, "caller_id and role are required strings.")
    students = store.students
    if role == "teen" and caller_id in students:
        linked = {caller_id}
    elif role == "parent" and caller_id in store.parents:
        linked = {
            sid for sid in store.parents[caller_id]["student_ids"]
            if sid in students and caller_id in students[sid]["parent_ids"]
        }
    elif role == "coach" and caller_id in store.coaches:
        linked = {
            sid for sid in store.coaches[caller_id]["student_ids"]
            if sid in students and caller_id == students[sid]["coach_id"]
        }
    else:
        raise ToolError(FORBIDDEN, "This caller_id is not a known user with this role.")
    return Caller(caller_id, role, frozenset(linked))


def get_student(store, caller, student_id):
    student = store.students.get(canonical_id(student_id))
    if student is None:
        raise ToolError(NOT_FOUND, "No student has this id. Use list_students to get valid ids.")
    _require_link(caller, student["student_id"])
    return student


def get_session(store, caller, session_id):
    session = store.sessions.get(canonical_id(session_id))
    if session is None:
        raise ToolError(NOT_FOUND, "No session has this id. Use list_sessions to get valid ids.")
    _require_link(caller, session["student_id"])
    return session


def visible_faqs(store, caller):
    """Entries this caller may read, keeping only the newest answer to each question."""
    newest = {}
    for faq in store.faqs:
        if faq["audience"] != "all" and not caller.is_staff:
            continue
        key = faq["question"].strip().casefold()
        if key not in newest or faq["updated_at"] > newest[key]["updated_at"]:
            newest[key] = faq
    return list(newest.values())


def _require_link(caller, student_id):
    if student_id not in caller.student_ids:
        raise ToolError(
            FORBIDDEN,
            "The caller is not linked to this student. Do not retry; nothing about "
            "this student can be shared with or changed by the caller.",
        )
