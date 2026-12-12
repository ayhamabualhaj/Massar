# Editable scheduling settings

Five files, all edited by the department. Save them before running `main.py`; a mistake stops the run and names the file and line.

| File | What it sets |
|---|---|
| `rules.csv` | the time limit, the term being scheduled, two teacher-load switches, where the course demand comes from, how full a section must be, how full a course must be to open, whether a student may miss a course that cannot fit, and whether a section may be published without a teacher |
| `major_students.csv` | how many students each major has |
| `rooms.csv` | the rooms and their capacities |
| `courses.csv` | which courses are offered this term, and whether each meets in a classroom, a lab or either |
| `teachers.csv` | the teachers, their loads and the courses each may teach |

## rules.csv

One `setting,value` row each. A setting left out takes the default shown; a misspelt name or a bad value stops the run.

- `time_limit_minutes` (default 15, now 60): the maximum time for preparation and timetable search. For example, `0.5` means 30 seconds. The maximum is 1440. A run can finish early. The command-line option `--seconds` overrides this setting for one run, and `--deterministic-work` uses its own work limit per phase.
  On a large run with teachers, section search aims to hand a plan to staffing after 60% of the available time. If it is still looking for its first plan, the same search continues up to the overall deadline. A plan found during that extra time goes to staffing immediately.
- `current_year` and `current_semester` (`1` or `2`): the term being scheduled. They have no default.
- `extra_only_after_every_base_load_is_full` (`1` or `0`, default 1): `1` applies the department rule that nobody teaches extra hours while another teacher is below base. `0` (the current setting) lets a teacher take up to their extra hours even then; the timetable score still prefers filling base loads first and spreading extra hours, so extra hours appear only where the qualifications need them (`teacher_load_score` in the results).
- `extra_hours_shared_evenly` (`1` or `0`, default 1): `1` keeps every teacher's extra within 3 hours of the largest (with the previous switch at 0: among teachers at their base load). It is `0` now: T12 alone must teach about 5 extra hours, and some teachers at base have no further course they may teach, so strict sharing has no timetable.
- `demand_source` (`forecast` or `students`, default `forecast`, now `students`): where the course demand comes from.
  - `forecast`: the run projects demand from `major_students.csv` through the degree plans.
  - `students`: the demand comes from the student records in `student_optimizer/students/mock/`. Each student's next-term courses are chosen with the student planner's rules (failed courses first, then required courses in plan order, then electives spread evenly; field training alone once nothing else is left). The timetable is not built from those exact lists: students are grouped by major and study year, and each course counts the students of the group whose own list holds it. Every student is checked against the new timetable afterwards, with their own course list. Run it with the root `main.py`. The college `main.py` alone also works: without `--requests` it builds the course demand from the student records first, but it skips the check of every student afterwards.
- `minimum_section_fill_percent` (0 to 99, default 20, now 75): a section is opened only if its students fill at least this share of its room's seats (or of the course's section cap); otherwise its students are merged into the course's other sections. `75` means a 73-seat room needs at least 55 students. A course whose whole demand is smaller still keeps one section, so no student loses the course. A course too big for its biggest room may always split its students evenly over the fewest sections: 80 students with at most 78 seats per room make two sections of 40, even though 40 is under 75% of a 69-seat room.
- `minimum_course_fill_percent` (0 to 99, default 0, now 30): a course is not opened at all when its students fill less than this share of the smallest room it may use (the 13-seat lab for a course that may use labs). `30` closes a course of 3 students or fewer there. Its students take it later or outside the college; the run prints each closed course and lists it under `closed_courses` in the result. Online courses, projects and field training always stay open.
- `registration_percent` (1 to 100, default 100, now 80): no longer used. With `demand_source` `students` it was the share of the students who could take a course that were expected to register; since 2026-12-10 the demand is the students whose own course list holds the course, because the estimate gave first-year courses too few seats (e.g. 0613101: 268 students, 223 seats) and other courses too many.
- `students_may_miss_courses` (`1` or `0`, default 0, now 1): `0` gives every student group a week with no clashes, opening extra sections where needed. `1` lets a group leave out a course that cannot fit its week; those students take that course outside the college or in a later term. The search still misses as few registrations as it can (one missed registration costs more than any number of sections), and the result lists them under `missed_courses`. Together with `minimum_section_fill_percent`, this gives fuller sections instead of small ones opened for a few students.
- `sections_may_have_no_teacher` (`1` or `0`, default 0, now 1): `0` stops the run without a timetable when the sections cannot all be staffed. `1` publishes a section that no qualified teacher has room for without a teacher: its teacher column reads `غير مسند`, and the result lists it under `sections_without_teacher`. One section without a teacher costs more than every other preference, so it happens only when no full staffing exists. The section search still keeps each course within its teachers' combined hours.

After every run, each section moves to the smallest free room that fits it; its time, teacher and students stay the same, and the new rooms pass the same check. The run then prints the section fill for all sections, for courses with several sections and for courses with one section (`section_fill` in the result).

Each run also writes `courses_not_offered.csv` next to `timetable.csv`: every course of `courses.csv` with no section this term, with the students who asked for it and the reason: `عدد طلبة قليل` (closed by `minimum_course_fill_percent`), `لم تتسع لها الجداول` (requested, but every student missed it), `لا يوجد طلبة` (nobody needs it this term) or `غير مفعّلة` (`enabled` is 0).

## major_students.csv

The current number of students in each of the five majors: `SE` = Software Engineering, `CS` = Computer Science, `AI` = Data Science and AI, `CYBER` = Cybersecurity, `CIS` = Computer Information Systems. Every major must appear exactly once. The initial 190/188/171/150/192 values total 891 and are rough course-capacity estimates, not registrations.

The run splits each total across the admission years in proportion to the intake source (`extra information/student_numbers/student_expected_number_for_each_semester.csv`), where each major has the same intake every year, so the split is even. Second-semester cohorts are unknown there (`غير محدد`) and stay out. It then projects course demand from the degree plans and passes that demand to CP-SAT.

## rooms.csv

Room IDs, Arabic display names, types and positive capacities. Edit these fields or add a row for a new room. Existing rooms retain closures from the reference input. Room types must match course compatibility.

## courses.csv

The single list of 103 timetable courses: the college's courses from the degree plans (courses taught in other colleges, listed in `data/external.json`, are not here). Set `enabled` to `1` to offer a course or `0` to exclude it from the next intake-based timetable. Each switch applies to the course code across all majors. `category` gives each course's category (`Faculty Requirements`, `University Requirements`, `University Elective Courses`, `Faculty-College Elective Courses` or `Major Elective Courses`), and `catalog_types` lists its roles in the majors; filter on `تخصص اختياري` to see the major electives. The course roles come from `course_requirements/five_majors_curriculum.json`.

`room` sets where a course may meet: `classroom` (lecture classrooms only), `lab` (computer labs only), `both`, `online` (a set time, no room), or `no_room` for graduation projects and field training, which meet without a room or a time (the run stops if a course with class meetings is marked `no_room`). The values were taken from where each course met in the real schedule (`extra information/university_schedule/real_university_schedule.tsv`): only labs → `lab`, `Online` → `online`, and every other course `classroom` (no course uses `both` now). A course not in that schedule is `lab` if its name is a مختبر and `classroom` otherwise. A course marked `classroom` that is bigger than the biggest classroom (78 seats) gets two sections, split evenly (see `minimum_section_fill_percent`).

## teachers.csv

The active teachers, taken from the real university schedule (the placeholder `هـ . ت` is excluded). Set `active` to `0` to remove a teacher from the next run. Delete the file to schedule without teachers. `rank` is `مدرس` (lecturer), `دكتور` (doctor) or `أستاذ دكتور` (professor). Department load rules:

- **Base load (نصاب):** `base_weekly_hours`, 15 for a lecturer, 12 for a doctor and 9 for a professor (blank uses the rank's value).
- **Extra hours:** at most `max_extra_hours` above the base load (blank = 6).
- **Wants extra hours:** `wants_extra_hours` is the teacher's own choice, `1` or `0` (blank = 1). `1` lets them teach up to `max_extra_hours` above their base load; `0` keeps them at their base load, whatever `max_extra_hours` says. All teachers are `1` now (added 2026-12-12).
- **Base first** and **shared evenly** (every teacher's extra within 3 hours, one section, of the largest): switched in `rules.csv`.
- A teacher qualified for fewer hours than their base load is exempt from the last two rules and gets no extra.
- Every timetable is checked against these rules before it is published.
- `historical_weekly_hours` is reference only.

`courses`, the last column, lists the courses this teacher may teach, written by course name and separated by `;`, for example `نظم قواعد البيانات; مختبر نظم قواعد البيانات`. Several teachers may list the same course. Only faculty courses go here; courses owned by other departments (`data/external.json`) need no IT teacher. If a course has demand and no active teacher lists it, the run names the course and stops. An exact section assignment can be pinned in the optional `operations.json` (below).

- Field training has one course per major, each with its own supervisor, so write it with the major: `التدريب الميداني - CS`, `- CIS`, `- SE`, `- AI` or `- CYBER`.
- `الحوسبة عالية الأداء والبيانات الضخمة` has two codes (`0615334` for CS, CIS and SE, `0615434` for AI) but is one course with one teacher, so its name covers both.
- A misspelt or unknown course name stops the run and names the teacher and the course.
- The first choices came from the real schedule (`extra information/university_schedule/real_university_schedule.tsv`); the reasons are recorded in `extra information/teatchers/faculty_course_choices.csv`. On 2026-12-12 three labs that had one teacher were added to the teachers of their lecture (0612215 → T13, 0612223 → T09 and T14, 0615204 → T12), because one teacher could not fit all their Thursday sections.

## How the files are used

The program validates these files, applies the room capacities to its scheduling input, and uses the major totals when projecting course demand. Explicit `--requests` runs use their supplied registrations instead of these major totals. Update the compatibility table when introducing a new room type.

Turning off a course removes its projected sections from the next normal intake-based run. It does not erase the course from the degree plan: prerequisites and student progression still use the full curriculum. A section-list JSON supplied with `--input` uses its own room inventory and capacities. Intake forecasts use the project room settings. The course switches do not filter a `--fixed-sections` run, which schedules the section list explicitly supplied as input.

Saving a CSV does not update the existing timetable. The next run you start will use the new values and write its effective input to `the private run directory as input_snapshot.json`.

## Optional overrides (operations.json)

There is no `operations.json` now: the solver decides every time, room and teacher itself. Create `settings/operations.json` only when you need to override it, for example to pin an agreed section, cap a course, add travel time between buildings or record a teacher's preferred hours. For a standalone `--input`, put the same fields at the top level of the input JSON. Use stable section and teacher IDs. The example below illustrates the format with fictitious commitments. Supply the department-approved values for the term.

```json
{
  "course_rules": {
    "0302106": {"external_fixed": true, "building": "Science", "section_cap": 60},
    "0612102": {"section_cap": 40}
  },
  "commitments": [
    {"section_id": "CALC-A", "course_code": "0302106", "section_number": 1,
     "days": [2, 4], "duration": 90, "start": 510, "room_id": "EXT_SCIENCE_1"},
    {"section_id": "DM-A", "course_code": "0612102", "teacher_id": "T01"}
  ],
  "travel_minutes": {"Science": {"it_college": 15}, "it_college": {"Science": 15}},
  "teacher_policies": {
    "T01": {"max_daily_minutes": 300, "max_daily_span": 420, "idle_weight": 2,
            "preferred_start": 510, "preferred_end": 900, "preference_weight": 1}
  },
  "supervision": []
}
```

- Times are minutes from midnight. Sunday is 1, Monday 2, Tuesday 3, Wednesday 4, Thursday 5,
  Friday 6, and Saturday 7. Sunday/Tuesday/Thursday uses `[1, 3, 5]`. The numbering applies
  to patterns, commitments, room closures, instructor availability and exported meetings.
  New snapshots and results carry `"day_numbering": "sunday_first"`. Older Massar snapshots
  declare their calendar in `units.weekdays`. For an older standalone input without that
  calendar, set `"day_numbering": "monday_first"` before using it. Massar converts it on read.
- External fixed courses need one complete commitment per offered section. Commitments may provide `pattern_id` in place of `days` and `duration`. A fixed-list commitment identifies an existing section. In planning mode a commitment reserves an opened section whenever its course has demand. A room or instructor lock must be compatible with the source course.
- To bind rooms to buildings, append the optional `building` column to `rooms.csv` and set `building` in external room records. The optional `capacity_status` column records a verified seat count. Sections use rooms in their assigned building.
- Courses without a `building` rule are in `it_college` (IT courses) or `outside_it` (other departments). Travel times must use these names or a `building` named in `course_rules` or `rooms.csv`; an unknown name stops the run.
- Travel entries are directional. They apply to in-person meetings in the configured course buildings. Set both directions where required. An unspecified route has a zero-minute buffer. Online meetings carry no building travel requirement.
- Set section caps per course, including online courses. Room capacity continues to constrain physical sections. Daily staff limits are hard constraints. Idle and out-of-preference minutes are weighted during preference optimization.
- Graduation projects are split into teams of at most five students. Each team gets one supervisor automatically, chosen from the teachers who list that project in the `courses` column of `teachers.csv`. A team counts as one weekly teaching hour, and a teacher supervises at most three teams (fifteen students). Teams are shared as evenly as possible, and the hours count toward base load and weekly limits. If a project has more teams than its marked supervisors can take, the run stops and names the course; mark more supervisors.
- To choose a supervisor yourself, add `{"section_id":"0612490_room_free_1","teacher_id":"T07","weekly_minutes":60}` to `supervision`. Use the activity section ID from the run snapshot. Your rows are kept, count toward the three-team limit, and the remaining teams are assigned automatically. Field training supervision is only counted when listed here. The supervisor appears in both timetable views.
- The timetable covers IT courses only. Courses taught by other departments (science, languages and engineering) are switched off in `courses.csv`. The two engineering network labs, `0511336` مختبر شبكات الحاسوب and `0512443` مختبر أمن الشبكات, are taught by IT: they are not in `data/external.json`, they use IT computer labs, and their teachers list them in `teachers.csv` (initially the teachers of the matching lectures, `0612332` and `0612435`).
- Fixed course data lives outside `settings/`, in `data/`: `course_types.json` identifies labs, field training and graduation projects by code. `meeting_patterns.json` supplies estimate pattern IDs. `external.json` holds outside course ownership and inventory, used only if an outside course is switched back on. When inventory is verified, set each relevant room's `capacity_status` and `inventory_status` to `verified`.
- `data/forecast.json` controls semester count, intake sources, first-term credit range and elective requirements; the current term is in `rules.csv`. Adding a cohort year also requires matching rows in the intake source.
- In `verification`, mark `registrations`, `staff`, `room_requirements`, `meeting_patterns`, `travel`, and `class_sizes` true only after reconciliation. Official release also checks for unresolved audit issues. Courses explicitly approved for unrestricted staffing may be listed under `approved_unrestricted_courses`. Inactive-only qualification mappings fail validation.
- To retain a custom Arabic column order, supply `timetable_columns` as the complete ordered array of the existing CSV headers. Run with a separate output directory to preview the change.
