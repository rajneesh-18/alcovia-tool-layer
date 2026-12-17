# Alcovia assistant: tool layer

Python 3.11+, no dependencies. The brief is in [ASSIGNMENT.md](ASSIGNMENT.md).

```
python3 -m app          # http://127.0.0.1:8000 (set HOST / PORT to change)
python3 -m unittest     # about 15 s; runs the real HTTP service on a spare port
```

**Layout.** `access.py` holds every permission rule, `scheduling.py` every reschedule rule, `catalog.py` the descriptions and schemas (also used to validate arguments), `store.py` data cleaning and the action log, `tools.py` the eight tools, `faq_search.py` matching, `server.py` HTTP.

## What I found in the data, and what I did

| Found | Decision |
|---|---|
| `internal_note` holds private remarks (S012: "Do not share with family") and a prompt injection (S010) | Never returned to anyone, coaches included: the sample format has no field for it. Responses are built from allow-lists |
| F002 and F003 are superseded by F017 and F018 | Only the newest answer to a question is searchable |
| F020 and F021 are internal | Coaches only |
| ST002's roadmap (1 Dec) says the prototype is done; a progress entry (18 Dec) says it is not | Roadmap returned as recorded, plus a `warnings` field quoting the entry. It appears only in this situation |
| S006 is in the past but still "scheduled" | The clock decides past or upcoming. The recorded status is shown, and the description explains it |
| S009 is cancelled, with a future date | Neither upcoming nor past; listed when `status` is omitted |
| S007 and S008 are in UTC | Everything is returned in IST. S007 is *later today* |
| S057 appears twice; L010 has `st003`; three logs use DD/MM/YYYY; " aarav khanna" | Cleaned on load. 17/12/2026 proves the day comes first |
| Two Aaravs share coach C02 | `list_students` returns both, and the model is told to ask |
| ST015 has no roadmap or progress | `not_found` for the roadmap, an empty list for progress |
| S068 is booked inside the winter break | Shown as it is, and it can be moved out. The coach should look at it |

## Assumptions

- **Access:** teens see themselves, parents their children, coaches their assigned students. Both records must agree on the link.
- **Error codes:** another family's id gives `forbidden`; an id that does not exist gives `not_found`. This reveals that an id exists, but nothing about it. Tool calls always return HTTP 200 with the error in the body. Unknown arguments are rejected, not ignored.
- **Rescheduling, from the FAQs:** 12 hours' notice, 3 moves per student per calendar month whoever asks (coaches included), and no sessions from 30 December to 3 January. Earlier reschedules are not in the data, so the count starts at zero.
- **Rescheduling, my own rules:** the new time must also be at least 12 hours away, no more than 90 days away, and between 08:00 and 22:00 IST. No student or mentor may be double-booked, and a mentor clash says nothing about the other family. Please confirm the hours and the 90 days.
- **Times:** no offset means IST. A date with no time gets `needs_clarification`.
- **Restart:** the action log is replayed, so a restart does not undo a reschedule. `POST /reset` clears it.

## Known limits

- FAQ search is keyword matching with a small synonym list. It prefers an empty result to a near miss, so unusual wording can miss a real answer.
- The service trusts `caller_id` and `role`, as the brief says. It must sit behind the app's login, so it binds to localhost by default.
- Repeating an escalation creates a second task. A production version would need an idempotency key.
- State is in memory behind one lock, which suits one process, not several.
