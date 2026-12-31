# Massar data: input and output

[`input/`](input) holds the data Massar takes from the university database. The planners
(college, student and exam) read these files and nothing else for this data. The Python files next to it define the format and check it. The database team's job is to write these files in this exact format. Massar's job is
everything after that.

The database holds two kinds of data, and both arrive in these files: the university's records
(courses, plans, students, teachers, rooms) and **the college's own choices**, which college staff
edit in the front end (which courses to open, teacher loads, room capacities, the rules in
`rules.json` and the student counts in `major_students.json`). See [What the college edits](#what-the-college-edits-in-the-front-end).

**Today the files hold the current hand-made data,** exported from the old settings files.
**`students.json` holds 891 mock students, not real ones** (see
[the mock students note](mock_students/README.md)). When the API is ready,
it replaces the files with real data in the same format, and the optimizers keep working
unchanged.

| File | What it holds | Today |
|---|---|---|
| [`courses.json`](input/courses.json) | every course in the study plans: name, credit hours, kind, who teaches it, offered or not | 158 courses |
| [`programs.json`](input/programs.json) | each major and its study plan, with prerequisites | 5 majors |
| [`students.json`](input/students.json) | each student's major and every course attempt so far | 891 mock students |
| [`teachers.json`](input/teachers.json) | the teachers, their load and the courses each can teach | 23 teachers |
| [`rooms.json`](input/rooms.json) | the college's rooms and labs with their capacity | 16 rooms |
| [`rules.json`](input/rules.json) | the college's rules: term, load switches, demand source, fill limits | term 2026/1 |
| [`major_students.json`](input/major_students.json) | how many students each major has (for the forecast) | 891 students |
| [`outside_sections.json`](input/outside_sections.json) | the sections other faculties teach for the college's students (calculus, physics, English for IT...) | 16 sections, estimated times |

[`student.json`](input/student.json) holds the one student whose week is planned: `program_id`,
`previously_enrolled` and `settings`, as in [students.json](#studentsjson) but without `student_id`. The `check` command
checks it too. A course code that is not in `courses.json` is refused, by `check` and by the planner.
Only the student planner reads it, so changing it never makes the college timetable look out of date.

Another file, [`exams.json`](input/exams.json), holds the exam profiles (midterm, final). Only
the exam planner reads it (`load_exams()`), and it is not part of the input fingerprint, so
changing an exam date never makes the college timetable look out of date. See [exams.json](#examsjson).

Another file, [`limits.json`](input/limits.json), holds the cores, RAM and time each optimizer
may use (`load_limits()`). It is not part of the fingerprint either. See [limits.json](#limitsjson).

## output/

What Massar calculates from that data. It is also the channel between the planners:
each one writes only into its own folder and reads only from the others', so neither depends
on how the other's code is laid out. Nothing in `output/` ever goes back into `input/`.

| File | What it holds | Written by | Read by |
|---|---|---|---|
| [`output/college/timetable.csv`](output/college/timetable.csv) | the published college timetable | the college optimizer, after a run passes every check | the student planner, the exam planner |
| `output/college/courses_not_offered.csv` | courses the run did not offer, and why | the college optimizer | people |
| [`output/college/timetable.json`](output/college/timetable.json) | both files above in one, with IDs in place of names (see [timetable.json](#timetablejson)) | the college optimizer | the backend |
| [`output/university_timetable.csv`](output/university_timetable.csv) | the college timetable plus the outside sections (`input/outside_sections.json`): every section an IT student can choose from. The same for every student, so it is built once | the student side, right after the college publishes; rebuilt automatically when older than its sources | the student planner, the confirmed courses step, the website |
| `output/student/course_requests.json` | the course demand built from the student records | the student planner's demand step | the college optimizer, when `demand_source` is `students` |
| `output/student/confirmed_courses.csv` | the courses each student can really take in the published timetable | the student side's confirmed courses step | the exam planner, people |
| `output/student/student_schedule.csv` | the weekly schedule of the student chosen for the run | the student planner | people |
| `output/student/student_schedule.json` | the same sections with IDs and no course names (see the [student planner](../student_optimizer/README.md#results)) | the student planner | the backend |
| `output/exam/<profile>/exam_schedule.csv` (`midterm/`, `final/`) | the exam schedule of one profile: each exam's time and rooms | the exam planner | people |
| `output/exam/<profile>/exam_schedule.json` | the same rows without the course name, and days as numbers (see [exam_schedule.json](#exam_schedulejson)) | the exam planner | the backend |

```
input/ ──► student demand ──► output/student/course_requests.json ──► college
                                                                        │
output/college/timetable.csv + input/outside_sections.json ──► output/university_timetable.csv (built once)
                                                                        │
output/student/confirmed_courses.csv ◄── confirmed courses ◄───────────┤
output/student/student_schedule.csv  ◄── plan a student ◄──────────────┘
```

[`run_college.py`](../scripts/README.md) rebuilds the demand before every students-mode college run. `college_timetable.py`
run alone only reads it, and stops when it is missing or older than the student data. Each run keeps its own copy
in the college's run store. The college timetable and the university timetable are tracked in
Git; `output/student/` and `output/exam/` are not (they change with every run and list every student).
Each run's full details (result, input snapshot, reports) stay in the optimizer's private run
store, not here.

### timetable.json

```json
{"schema_version": 1,
 "sections": [{"course_code": "0612102", "section_number": 1, "teacher_id": "T04", "students": 46,
               "max_students": 69, "start": "11:30", "end": "13:00", "days": [1, 3], "room_id": "T103"}],
 "courses_not_offered": [{"course_code": "0613313", "students": 12, "reason": "عدد طلبة قليل", "type": "all"}]}
```

- `days` are numbers from `0` (Sunday) to `6` (Saturday). The input files use the same numbers.
- `teacher_id` and `room_id` are the IDs in `teachers.json` and `rooms.json`.
- An online section has a time but `room_id` is `null`, and so is `max_students` (no limit).
- Graduation projects and field training have no meeting: `start`, `end` and `room_id` are `null` and
  `days` is empty.
- `students` of a course not offered is `null` when the course is switched off (`offered` is false).

### exam_schedule.json

A list with one object per row of `exam_schedule.csv`, with the same column names and values, except:

- there is no course name (`اسم المادة`);
- the day (`اليوم`) is a number from `0` (Sunday) to `6` (Saturday), as in `timetable.json`.

The exact rules for every input field are in [`schemas/`](schemas), one JSON Schema per file
(JSON Schema draft 2020-12). They are generated from the models in
[`models/contract.py`](models/contract.py), which are the single source of truth. The
schemas work with FastAPI and Pydantic directly.

## Delivering data

1. Write all eight files. Each one is a UTF-8 JSON object:
   `{"schema_version": 1, "<items>": [ ... ]}` (in `rules.json`, `rules` is an object, not a list).
2. Check them: `.venv/bin/python -m massar_data.cli.main check` (or `check /path/to/folder`). It prints
   `valid` and exits with 0, or names the file, the record and the problem and exits with 1.
3. Replace the eight files together. A half-replaced folder (new students, old courses) can be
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

Every course in a study plan must be listed, and every listed course must be in at least one
plan. A course is scheduled by the college or taught outside it, not both. University
requirements and electives are neither: students take them, but neither timetable places them.

## programs.json

```json
{"program_id": "AI", "name": "علم البيانات والذكاء الاصطناعي", "plan_year": 2026,
 "major_elective_credits": 9, "university_elective_credits": 9,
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
| `major_elective_credits` | yes | credit hours of major electives (`تخصص اختياري`) a student must pass to graduate, 0 to 60 |
| `university_elective_credits` | yes | credit hours of university electives (`جامعة اختياري`) a student must pass to graduate, 0 to 60 |
| `courses[].code` | yes | a course in `courses.json`, once per program |
| `courses[].category` | yes | `جامعة إجباري`, `جامعة اختياري`, `كلية إجباري`, `تخصص إجباري` or `تخصص اختياري` |
| `courses[].elective_basket` | no | the university elective group (`العلوم الإنسانية`, ...) |
| `courses[].prerequisites` | no | courses that must be passed first. `concurrent_allowed: true` means it may be taken in the same term |
| `courses[].minimum_completed_hours` | no | credit hours a student must have passed first |

The order of `courses` is the plan's order. The study-plan builder and the student course choice
depend on it. The college forecast builds every major's study paths with one value of each
elective field, so for now every program must give the same two numbers (today 9 and 9).

## students.json

```json
{"student_id": "2004_AI_001", "program_id": "AI",
 "previously_enrolled": [{"course_code": "0202099", "status": "passed"},
                         {"course_code": "0613101", "status": "failed"},
                         {"course_code": "0613101", "status": "passed"}],
 "settings": {"difficulty": "medium", "requested_courses": [], "demanding": [], "preferred_days": [],
              "time_window": null, "lunch_break": null, "target_credits": null, "credit_limits": null}}
```

| Field | Required | Meaning |
|---|---|---|
| `student_id` | yes | stable ID. The student's course choice is seeded by it, so the same student always gets the same draw |
| `program_id` | yes | the student's major |
| `previously_enrolled` | no | every attempt so far, oldest first: `passed`, `failed`, `in_progress` or `unknown`. A course may appear more than once |
| `settings` | yes | what the student chose on the website for planning their week, every field of it (below). Never null |

Only the major, the record and the student's own choices are needed. No names, grades or
personal data: the optimizers don't use them, so the database shouldn't send them.

### What the backend must send in `settings`

**Send all eight fields, for every student, every time.** The backend is the only place that holds
the defaults. Massar never fills one in: a missing field is an error that names it. A student who
chose nothing special looks like this:

```json
"settings": {"difficulty": "medium", "requested_courses": [], "demanding": [], "preferred_days": [],
             "time_window": null, "lunch_break": null, "target_credits": null, "credit_limits": null}
```

| Field | Value | Null allowed? | Meaning |
|---|---|---|---|
| `difficulty` | `"easy"`, `"medium"` or `"hard"` | no | the pace: 9–12, 13–15 or 16–18 hours in a regular term |
| `requested_courses` | list of course codes | no, send `[]` for none | eligible courses the student wants for sure |
| `demanding` | list of course codes | no, send `[]` for none | courses the student finds hard, to spread over the week |
| `preferred_days` | list of days, 0 = Sunday … 6 = Saturday | no, send `[]` for no wish | the days the student wants classes on. For a day off, send the other days |
| `time_window` | `{"start": "09:00", "end": "14:00"}`, one of the two may be left out | yes: no wish | the hours the student wants classes in |
| `lunch_break` | `{"start": "12:00", "end": "14:00", "minutes": 45}`; `minutes` is the length of the break (30 when left out) | yes: no wish | a daily break inside this period |
| `target_credits` | whole number, 0 or more | yes: no personal target | the credit hours the student aims for |
| `credit_limits` | `{"min": 9, "max": 12}`, both whole numbers | yes: the year rules decide | fixed bounds on the scheduled hours |

Times are `"09:00"` or minutes after midnight. Inside `time_window` and `lunch_break`, **leave out a field
that is not used; a null there is an error.** The three wishes are not strict rules: the planner follows
them as far as the sections allow, `preferred_days` first, then `time_window`, then `lunch_break`. For
example, a student who wants Thursday off and to finish by 14:00:

```json
"preferred_days": [0, 1, 2, 3], "time_window": {"end": "14:00"}, "lunch_break": null
```

The check (`python -m massar_data.cli.main check`) refuses missing fields, wrong types, wrong nulls and course
codes that are not in `courses.json`. These rules are checked only when the student's week is planned, so the
backend should follow them itself:

- With `credit_limits`, `min` is not above `max`, and `target_credits` lies between them.
- `time_window` has `start`, `end` or both. In both wishes `end` is after `start`, and the lunch `minutes` fit between them.
- A course code appears once in each list.

Only the student planner reads `settings`, when it plans that one student's week. The demand
sent to the college and the timetable check use the major and the record alone, so a student's
wishes never change which sections the college opens. For those two jobs every student gets the same
fixed settings, `NEUTRAL_SETTINGS` in `student_optimizer/core/request.py`.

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
| `capacity_status` | no | for example `verified` once the seats were counted |

Only the IT college's own rooms.

## rules.json

The college's own rules. College staff set them in the front end; the database stores them and
sends them here.

```json
{"schema_version": 1,
 "rules": {"current_year": 2026, "current_semester": 1,
           "demand_source": "students", "minimum_section_fill_percent": 50, "...": "..."}}
```

Only `current_year` and `current_semester` are required; any rule left out takes the
default shown. Switches are JSON `true` or `false`.

| Rule | Allowed | Default | Meaning |
|---|---|---|---|
| `current_year` | 2000 to 2100 | required | the year of the term being scheduled |
| `current_semester` | `1` or `2` | required | the term being scheduled |
| `extra_only_after_every_base_load_is_full` | switch | `true` | **base first**: nobody teaches extra hours while another teacher is below base. With `false`, the timetable score still prefers filling base loads first and spreading extra hours |
| `extra_hours_shared_evenly` | switch | `true` | every teacher's extra stays within 3 hours (one section) of the largest |
| `demand_source` | `forecast` or `students` | `forecast` | where course demand comes from. `forecast` projects it from `major_students.json` through the study plans. `students` chooses each student's next-term courses from `students.json` (failed courses first, then required courses in plan order, then electives spread evenly), and every student is checked against the new timetable afterwards |
| `minimum_section_fill_percent` | 0 to 99 | 20 | a section opens only if its students fill this share of its room (or the course's section cap); otherwise they join the course's other sections. A course whose whole demand is smaller keeps one section, and a course too big for its biggest room may always split evenly |
| `minimum_course_fill_percent` | 0 to 99 | 0 | a course is not opened at all when its students fill less than this share of the smallest room it may use. Online courses, projects and field training always stay open |
| `students_may_miss_courses` | switch | `false` | `true` lets a student group leave out a course that cannot fit its week (taken later or outside the college) instead of opening extra sections. The search still misses as few as it can, and lists them under `missed_courses` |
| `sections_may_have_no_teacher` | switch | `false` | `true` publishes a section no qualified teacher has room for without a teacher (`غير مسند`) instead of stopping. It happens only when no full staffing exists |

## major_students.json

How many students each major has. College staff set the numbers in the front end. One row for
every program in `programs.json`, with at least one student in total. Used only when
`demand_source` in `rules.json` is `forecast`: each total is split across the admission years by
the intake file, then projected through the study plans.

```json
{"schema_version": 1,
 "major_students": [{"program_id": "SE", "students": 190}, {"program_id": "CS", "students": 188}]}
```

| Field | Required | Meaning |
|---|---|---|
| `program_id` | yes | a program in `programs.json`, once |
| `students` | yes | how many students the major has, 0 to 100000 |

## outside_sections.json

The sections of the courses other faculties teach for the college's students: calculus,
statistics, linear algebra, physics, English for IT and the engineering logic-design courses.
The college optimizer does not schedule them; the student planner fits them into each
student's week next to the college's own sections.

```json
{"course_code": "0302106", "section_number": 1, "days": [0, 2, 4], "start": "08:30", "end": "09:30",
 "room": "قاعة العلوم", "teaching_location": "كلية العلوم", "teacher": null,
 "students": null, "max_students": null, "note": "موعد تقديري؛ استبدله بموعد الكلية المعنية"}
```

| Field | Required | Meaning |
|---|---|---|
| `course_code` | yes | a course in `courses.json` with an `outside_department` |
| `section_number` | yes | 1 to 999, once per course |
| `days` | yes | the days it meets, `0` = Sunday ... `6` = Saturday, each once |
| `start`, `end` | yes | the time on each of those days, `HH:MM` on a 24-hour clock; `end` after `start` |
| `room` | yes | the room or hall, as the student should read it |
| `teaching_location` | yes | the faculty or building (`كلية العلوم`, `كلية الهندسة`, ...) |
| `teacher` | no | the teacher's name, or `null` while not known |
| `students` | no | students registered so far, or `null` |
| `max_students` | no | the seat limit, or `null` when not known |
| `note` | no | shown to the student, for example that the time is an estimate |

Today the times are estimates (the `note` says so) until the other faculties publish theirs.

## What the college edits in the front end

The front end must let college staff change these values. Everything else comes from the
university's records.

| File | What the college edits |
|---|---|
| `courses.json` | `offered` (open the course this term or not), `room` (classroom, lab, online...) |
| `teachers.json` | `active`, `base_weekly_hours`, `max_extra_hours`, `wants_extra_hours`, `courses` (who may teach what) |
| `rooms.json` | `capacity`, `capacity_status` |
| `rules.json` | every rule |
| `major_students.json` | every count |

A new course, teacher or room that appears in the records should get the defaults shown in its
table until the college edits it (for example, a teacher's load follows their rank).

## Not in this folder

These are Massar's working files. They stay with Massar and the database does not send them:

- `college_optimizer/data/`: the historical section templates, meeting patterns and the settings
  both demand modes use (`scheduling.json`).
- `college_optimizer/data/forecast/`: the forecast's method, saved study plans and intake file
  (how the forecast spreads `major_students.json` over the admission years).

## Open questions for the database team

- **Historical sections.** `college_optimizer/data/massar_section_templates.json` holds the past
  term's sections (meeting patterns, room types) that the planner starts from. If the database
  has past timetables, they could come from there too.

## limits.json

How much of the computer each optimizer may use. The admin edits it; its schema is
[`limits.schema.json`](schemas/limits.schema.json).

```json
{"schema_version": 1, "limits": {
  "college": {"cores": 8, "ram_mb": 16384, "time_limit_minutes": 120},
  "exam":    {"cores": 8, "ram_mb": 4096,  "time_limit_minutes": 1},
  "student": {"cores": 1, "ram_mb": 1024,  "time_limit_seconds": 10}}}
```

Any limit left out, or the whole file, takes its default. A wrong value is an error.

| Limit | Allowed | Default (college / exam / student) | Meaning |
|---|---|---|---|
| `cores` | 1 to 256 | 8 / 8 / 1 | processor cores the solver may use; more than the computer has means all it has |
| `ram_mb` | 512 to 1048576 | 16384 / 4096 / 1024 | the search stops when the program reaches this much RAM. Approximate, and **checked on Linux only**: on Windows it has no effect yet |
| `time_limit_minutes` (college, exam) | more than 0, up to 1440 | 15 / 1 | the longest the search may take; `0.5` is 30 seconds. For the college it includes the preparation |
| `time_limit_seconds` (student) | 1 to 3600 | 10 | the longest one student's whole search may take |

The student limits are for one student and the same for all. How many students are planned at
once is up to the backend. For one run, `--seconds` overrides the college or exam time, and
`--workers` and `--memory-mb` the college cores and RAM.

## exams.json

```json
{"schema_version": 1, "profiles": {
  "midterm": {"start_date": "2026-11-15", "end_date": "2026-11-26", "duration_minutes": 60,
              "weekdays_off": [5, 6], "dates_off": [{"date": "2026-11-18", "reason": "يوم وطني"}],
              "rooms_busy_with_lectures": true, "computer_exams": ["0612112"]},
  "final":   {"start_date": "2027-01-10", "end_date": "2027-01-21", "duration_minutes": 60,
              "weekdays_off": [5, 6]}}}
```

Each profile is planned on its own (`--profile midterm`). Profile names use letters, digits,
`_` and `-`; add as many as needed. Every day of the period has exams except the weekdays in
`weekdays_off` (Friday and Saturday are off because they are listed) and the dates in `dates_off`.

| Field | Required | Meaning |
|---|---|---|
| `start_date`, `end_date` | yes | the period, `YYYY-MM-DD`, both included |
| `duration_minutes` | yes | how long each exam lasts |
| `start_times` | no | the times an exam may start each day, such as `["08:30", "10:00"]`; at least one exam length apart. When given, `day_start`, `day_end` and `break_minutes` are not used |
| `day_start`, `day_end` | no, default `09:00` / `17:00` | the first exam starts at `day_start`, the last ends by `day_end` |
| `break_minutes` | no, default 0 | the gap between two exams; 0 runs them back to back |
| `weekdays_off` | no | weekdays with no exams for the whole period: 0 = Sunday ... 6 = Saturday. List Friday (5) and Saturday (6) here |
| `dates_off` | no | single days with no exams, each `{"date", "reason"}`; must be inside the period |
| `max_exams_per_day` | no, default 2 | the most exams one student may sit in a day |
| `rooms_busy_with_lectures` | no, default `false` | `true` while lectures still run (midterms): a room with a lecture at that time is not used. Students may miss a lecture for an exam |
| `computer_exams` | no | courses (all in `courses.json`) whose exam is on computers, in a lab (`rooms.json` type `computer_lab`); every other exam is on paper, in a classroom |
