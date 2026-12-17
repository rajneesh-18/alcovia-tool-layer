"""Loads the JSON files, cleans them once, and owns all mutable state.

Everything past this module can assume: ids are canonical, dates are `date`,
times are IST `datetime`, and there are no duplicate rows.
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))  # no daylight saving, so a fixed offset is exact


def canonical_id(value):
    return value.strip().upper()


def clean_name(value):
    name = " ".join(value.split())
    return name.title() if name.islower() else name


def parse_log_date(value):
    """Logs are ISO, except a few typed as DD/MM/YYYY (17/12/2026 proves the order)."""
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(value.strip(), fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognised date in data: {value!r}")


def index_by(rows, key):
    """Index rows by id. Identical duplicates collapse; conflicting ones stop startup."""
    index = {}
    for row in rows:
        if index.setdefault(row[key], row) != row:
            raise ValueError(f"conflicting rows for {key}={row[key]}")
    return index


class Store:
    def __init__(self, data_dir, log_path):
        self.data_dir = Path(data_dir)
        self.log_path = Path(log_path)
        self._load()
        self._replay_log()

    def reset(self):
        self.log_path.write_text("", encoding="utf-8")
        self._load()

    def record_action(self, tool, caller, details):
        """Append one successful action to the log. Written before state changes."""
        entry = {
            "at": self.now.isoformat(),
            "tool": tool,
            "caller_id": caller.id,
            "role": caller.role,
            **details,
        }
        with self.log_path.open("a", encoding="utf-8") as log:
            log.write(json.dumps(entry) + "\n")  # ASCII-escaped, so any text stays on one line
        self.actions.append(entry)

    def count_actions(self, tool):
        return sum(action["tool"] == tool for action in self.actions)

    def _read(self, name):
        return json.loads((self.data_dir / f"{name}.json").read_text(encoding="utf-8"))

    def _load(self):
        self.now = datetime.fromisoformat(self._read("meta")["now"]).astimezone(IST)
        self.actions = []
        self.parents = index_by(self._read("parents"), "parent_id")
        self.coaches = index_by(self._read("coaches"), "coach_id")
        self.students = index_by(self._read("students"), "student_id")
        self.roadmaps = index_by(self._read("roadmaps"), "student_id")
        self.sessions = index_by(self._read("sessions"), "session_id")
        self.progress_logs = self._read("progress_logs")
        self.faqs = self._read("faqs")

        for student in self.students.values():
            student["name"] = clean_name(student["name"])
        for session in self.sessions.values():
            session["start"] = datetime.fromisoformat(session["start"]).astimezone(IST)
        for log in self.progress_logs:
            log["student_id"] = canonical_id(log["student_id"])
            log["date"] = parse_log_date(log["date"])

    def _replay_log(self):
        """Re-apply logged actions, so a restart does not undo a family's reschedule."""
        if not self.log_path.exists():
            return
        for line in self.log_path.read_text(encoding="utf-8").splitlines():
            action = json.loads(line)
            self.actions.append(action)
            if action["tool"] == "reschedule_session":
                start = datetime.fromisoformat(action["new_start"])
                self.sessions[action["session_id"]]["start"] = start.astimezone(IST)
