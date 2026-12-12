# Input data contract

[`data/`](data) holds the data Massar takes from the university database. Both optimizers (the
college timetabler and the student planner) read these five files and nothing else for this
data. The Python files next to it define the format and check it. The database team's job is to write these files in this exact format. Massar's job is
everything after that.

**Today the files hold the current hand-made data,** exported from the old settings files.
**`students.json` holds 891 mock students, not real ones** (see
[the mock students note](../student_optimizer/students/mock/README.md)). When the API is ready,
it replaces the files with real data in the same format, and the optimizers keep working
unchanged.

| File | What it holds | Today |
|---|---|---|
| [`courses.json`](data/courses.json) | every course in the study plans: name, credit hours, kind, who teaches it, offered or not | 158 courses |
| [`programs.json`](data/programs.json) | each major and its study plan, with prerequisites | 5 majors |
| [`students.json`](data/students.json) | each student's major and every course attempt so far | 891 mock students |
| [`teachers.json`](data/teachers.json) | the teachers, their load and the courses each can teach | 23 teachers |
| [`rooms.json`](data/rooms.json) | the college's rooms and labs with their capacity | 16 rooms |

The exact rules for every field are in [`schemas/`](schemas), one JSON Schema per file
(JSON Schema draft 2020-12). They are generated from the models in
[`models/contract.py`](models/contract.py), which are the single source of truth. The
schemas work with FastAPI and Pydantic directly.

## Delivering data

1. Write all five files. Each one is a UTF-8 JSON object:
   `{"schema_version": 1, "<items>": [ ... ]}`.
2. Check them: `.venv/bin/python -m massar_input check` (or `check /path/to/folder`). It prints
   `valid` and exits with 0, or names the file, the record and the problem and exits with 1.
3. Replace the five files together. A half-replaced folder (new students, old courses) can be
   valid but wrong. Write to a new folder, check it, then swap it in. `MASSAR_INPUT=/path`
   points the optimizers at another folder without moving anything.

Every run of the college optimizer records a SHA-256 fingerprint of these files
(`run_metadata.input_folder_sha256` in `result.json`), so every timetable can be traced back to
the exact data it was built from.

## General rules

- **Unknown fields are errors.** A misspelt field name stops the check. It doesn't get silently
  ignored.
- **Course codes are text of seven digits,** `"0612102"`, never numbers, so leading zeros survive.
- **IDs** (`student_id`, `teacher_id`, `room_id`, `program_id`) use only letters, digits, `_`
  and `-`, up to 64 characters. They must be unique in their file and must stay the same from
  one delivery to the next.
- **Order matters** in `programs.json` (plan order) and `students.json` (the order students are
  processed in). Send a stable order, for example by ID.
- **Every reference must exist:** a plan's course must be in `courses.json`, a student's
  `program_id` in `programs.json`, a teacher's course must be one the college schedules.
- `schema_version` is `1`. It goes up only when the format changes in a way older readers
  can't handle. Massar refuses a version it doesn't know.

## courses.json

```json
{"code": "0614211", "name": "قضايا مهنية وأخلاقية في الحوسبة", "credit_hours": 3,
 "scheduled_by_college": true, "offered": true, "room": "classroom"}
{"code": "0303106", "name": "الفيزياء العامة لطلبة الحاسوب", "credit_hours": 3,
 "outside_department": "science"}
```

| Field | Required | Meaning |
|---|---|---|
| `code` | yes | seven-digit course code |
| `name` | yes | Arabic name |
| `credit_hours` | yes | 0 to 30 |
| `kind` | no, default `lecture` | `lecture`, `lab`, `field_training` or `graduation_project` |
| `scheduled_by_college` | no, default `false` | `true` for the courses the IT college puts in its own timetable |
| `offered` | no, default `false` | offered this term (read only when `scheduled_by_college`) |
| `room` | no | where it meets: `classroom`, `lab`, `both`, `online` (a set time, no room) or `no_room` (projects and field training). Missing keeps the room type of the course's past sections |
| `outside_department` | no | the faculty that teaches it for the college: `languages`, `science`, `engineering` |
| `outside_needs_lab` | no, default `false` | that outside course needs a lab |

Every course in a study plan must be listed, and every listed course must be in at least one
plan. A course is scheduled by the college or taught outside it, not both. University
requirements and electives are neither: students take them, but neither timetable places them.

## programs.json

```json
{"program_id": "AI", "name": "علم البيانات والذكاء الاصطناعي", "plan_year": 2026,
 "courses": [
   {"code": "0201101", "category": "جامعة إجباري", "prerequisites": [{"code": "0201099"}]},
   {"code": "0612118", "category": "تخصص إجباري",
    "prerequisites": [{"code": "0612117", "concurrent_allowed": true}, {"code": "0612112"}]},
   {"code": "0615390", "category": "تخصص إجباري", "minimum_completed_hours": 90}
 ]}
```

| Field | Required | Meaning |
|---|---|---|
| `program_id` | yes | `SE`, `CS`, `AI`, `CYBER`, `CIS` |
| `name` | yes | Arabic name of the major |
| `plan_year` | yes | the plan's year |
| `courses[].code` | yes | a course in `courses.json`, once per program |
| `courses[].category` | yes | `جامعة إجباري`, `جامعة اختياري`, `كلية إجباري`, `تخصص إجباري` or `تخصص اختياري` |
| `courses[].elective_basket` | no | the university elective group (`العلوم الإنسانية`, ...) |
| `courses[].prerequisites` | no | courses that must be passed first. `concurrent_allowed: true` means it may be taken in the same term |
| `courses[].minimum_completed_hours` | no | credit hours a student must have passed first |

The order of `courses` is the plan's order. The study-plan builder and the student course choice
depend on it.

## students.json

```json
{"student_id": "2004_AI_001", "program_id": "AI",
 "previously_enrolled": [{"course_code": "0202099", "status": "passed"},
                         {"course_code": "0613101", "status": "failed"},
                         {"course_code": "0613101", "status": "passed"}]}
```

| Field | Required | Meaning |
|---|---|---|
| `student_id` | yes | stable ID. The student's course choice is seeded by it, so the same student always gets the same draw |
| `program_id` | yes | the student's major |
| `previously_enrolled` | no | every attempt so far, oldest first: `passed`, `failed`, `in_progress` or `unknown`. A course may appear more than once |

Only the major and the record are needed. No names, grades or personal data: the optimizers
don't use them, so the database shouldn't send them.

## teachers.json

```json
{"teacher_id": "T04", "name": "محمد ابو صالح", "active": true, "rank": "مدرس",
 "base_weekly_hours": 15, "max_extra_hours": 6, "wants_extra_hours": true,
 "courses": ["0612102", "0612112", "0616352", "0616466"]}
```

| Field | Required | Meaning |
|---|---|---|
| `teacher_id`, `name` | yes | stable ID and Arabic name |
| `active` | yes | `false` keeps the teacher on file but out of the timetable |
| `rank` | yes | `مدرس` (lecturer), `دكتور` (doctor) or `أستاذ دكتور` (professor) |
| `base_weekly_hours` | no | the base load (نصاب). Missing uses the rank's: 15, 12 or 9 |
| `max_extra_hours` | no | hours allowed above the base load. Missing means 6 |
| `wants_extra_hours` | no, default `true` | `false` keeps the teacher at the base load |
| `courses` | no | codes of the college courses this teacher can teach. Only `scheduled_by_college` courses |

At least one teacher must be active. A course with students and no active teacher who lists it
stops the run and names the course. A graduation project's supervisors are the teachers who
list it.

## rooms.json

```json
{"room_id": "T101", "name": "101تكنولوجيا", "type": "classroom", "capacity": 73}
```

| Field | Required | Meaning |
|---|---|---|
| `room_id`, `name` | yes | stable ID and display name |
| `type` | yes | `classroom` or `computer_lab` |
| `capacity` | yes | seats, 1 to 100000 |
| `building` | no | the building, when travel time between buildings matters |
| `capacity_status` | no | for example `verified` once the seats were counted |

Only the IT college's own rooms. The rooms of other faculties are estimates the department keeps
in `college_optimizer/data/external.json`.

## Not in this folder

These are the department's own decisions or Massar's working files. They stay with Massar and the
database does not send them:

- `college_optimizer/settings/rules.csv`: the term being scheduled, time limit and planning rules.
- `college_optimizer/settings/major_students.csv` and the intake file: the forecast used when
  there are no student records (`demand_source,forecast`).
- `college_optimizer/settings/operations.json` (optional): pinned sections, travel times,
  teacher preferences.
- `college_optimizer/data/`: meeting patterns, the forecast method, estimated outside rooms, and
  the historical section templates.
- `student_optimizer/students/`: the planner's example students and `settings.json`.

## Open questions for the database team

- **Historical sections.** `college_optimizer/data/massar_section_templates.json` holds the past
  term's sections (meeting patterns, room types) that the planner starts from. If the database
  has past timetables, they could come from there too.
- **Real outside rooms.** If the database knows the rooms of the science, languages and
  engineering faculties, they could replace the estimates.
- **The term.** The term being scheduled is set by hand in `rules.csv`. The database could
  send it with the data so the two can't disagree.
