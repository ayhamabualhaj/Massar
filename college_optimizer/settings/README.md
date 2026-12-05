# Editable scheduling settings

Save your settings before running `main.py`.

- **[Solver time limit](solver.json)** sets the maximum time for preparation and timetable search. Change `time_limit_minutes` from `15` to your preferred number of minutes. For example, `0.5` means 30 seconds. The maximum is 1440 minutes. A run can finish early. The command-line option `--seconds` overrides this setting for one run, and `--deterministic-work` uses its own work limit per phase.
  On a large run with teachers, section search aims to hand a plan to staffing after 60% of the available time. If it is still looking for its first plan, the same search continues up to the overall deadline. A plan found during that extra time goes to staffing immediately.

- `student/students.csv`: admission-year cohort weights by major. `SE` = Software Engineering, `CS` = Computer Science, `AI` = Data Science and AI, `CYBER` = Cybersecurity, `CIS` = Computer Information Systems. Semester `1` is the first semester and `2` is the second. An empty second-semester cell means the cohort is unknown and remains excluded; enter `0` for a known zero. These values determine how each major total is distributed across known cohorts during a normal intake-based run.
- `student/major_students.csv`: editable current student total for each of the five majors. Change the `students` number and save; the next normal `main.py` run divides it across the known cohorts in `students.csv`, projects course demand, and passes that demand to CP-SAT. The initial 190/188/171/150/192 values total 891 and are rough course-capacity estimates, not registrations. Every major must appear exactly once. Totals take precedence over the absolute counts in `students.csv`; its counts act as relative cohort weights.
- `rooms.csv` supplies room IDs, Arabic display names, types, and positive capacities. Edit these fields or add a row for a new room. Existing rooms retain closures from the reference input. Room types must match course compatibility.
- `courses/All Courses/courses.csv`: the single editable list of 111 timetable courses. Set `enabled` to `1` to offer a course or `0` to exclude it from the next intake-based timetable. Each switch applies to the course code across all majors. The course roles come from `course_requirements/five_majors_curriculum.json`.

- `teachers/teachers.csv`: the active teachers, taken from the real university schedule (the placeholder `هـ . ت` is excluded). Set `active` to `0` to remove a teacher from the next run. `rank` is `مدرس` (lecturer), `دكتور` (doctor) or `أستاذ دكتور` (professor). Department load rules:
  - **Base load (نصاب):** `base_weekly_hours`, 15 for a lecturer, 12 for a doctor and 9 for a professor (blank uses the rank's value).
  - **Extra hours:** at most `max_extra_hours` above the base load (blank = 6).
  - **Base first:** nobody gets extra hours while any teacher is still below their base load.
  - **Shared evenly:** when there are extra hours, every teacher's extra is within 3 hours (one section) of the largest, e.g. 3 h + 3 h, never 6 h + 0 h.
  - A teacher qualified for fewer hours than their base load is exempt from the last two rules and gets no extra.
  - Every timetable is checked against these rules before it is published.
  - `historical_weekly_hours` is reference only.
- Open **[faculty_courses/](teachers/faculty_courses/)** and choose the CSV named for the teacher. Find the course and set **`can_teach` to 1** to allow that teacher to teach it, or **0** to remove it from their choices. Keep every course row in each file. Several teachers may select the same course. If a course has demand and has no eligible active teacher, the run identifies the course and stops. An exact section assignment can be set in `operations.json`.
- Each file lists all faculty requirements and electives in the timetable catalog, including courses currently switched off. The term offering switch is in `courses/All Courses/courses.csv`. Courses owned by departments listed in `external.json` are excluded. Keep course codes as text to preserve leading zeros. When the faculty catalog changes, update the course rows in every teacher file. For a new teacher, copy an existing file, name it `<teacher_id> <teacher_name>.csv` using the roster in `teachers.csv`, and review every selection.
- The faculty files are built by `tools/teachers_from_schedule.py` from the real schedule (`extra information/university_schedule/real_university_schedule.tsv`). Each teacher gets 1 for the courses they taught (by code, or by name for courses renumbered in the new study plans), for labs nobody taught whose lecture they taught, and for at most 2 courses nobody taught from their own major (cyber security courses also go to Computer Science teachers). Everything else is 0. Review the choices in `extra information/teatchers/faculty_course_choices.csv`; rerunning the tool overwrites hand edits in the faculty files. `teachers/qualifications.csv` keeps the earlier list and still decides `0612099` and `0614100`, which have no faculty file row.
- `teachers/load_rules.json`: `"extra_only_after_every_base_load_is_full": true` applies the department rule that nobody teaches extra hours while another teacher is below base. `false` (the current setting) lets a teacher take up to their extra hours even then; the timetable score still prefers filling base loads first and spreading extra hours, so extra hours appear only where the qualifications need them (`teacher_load_score` in the results). `"extra_hours_shared_evenly": true` keeps every teacher's extra within 3 hours of the largest (with the first switch off: among teachers at their base load). It is `false` now: T12 alone must teach about 5 extra hours, and some teachers at base have no further course they may teach, so strict sharing has no timetable.
- `teachers/unavailable.csv`: times a teacher cannot teach, one row per period, for example `T05,أحد,08:00,10:00`. It starts empty.

Delete `teachers/teachers.csv` to schedule without teachers.

The other course folders are category lists for browsing. Edit the `enabled` column in `All Courses/courses.csv`; the category lists have no separate switches.

The course folders are `Faculty Requirements`, `University Requirements`, `University Elective Courses`, `Faculty-College Elective Courses`, and `Major Elective Courses`. The source catalog has no faculty/college elective type, and the current timetable has no university courses, so those three CSVs currently contain headers only. Source types `كلية إجباري` and `تخصص إجباري` both appear under `Faculty Requirements`; `تخصص اختياري` appears under `Major Elective Courses` unless the same course is required by another major. Keep the course codes unique across the folders.

To find every timetable course listed as `تخصص اختياري` for at least one major, open `courses/Major Elective Courses/all_elective_roles.csv`. It lists all 49 such course codes and the majors where each is elective. Edit their switches in `All Courses/courses.csv`.

The program validates these files, applies the room capacities to its scheduling input, and uses the major totals and cohort weights when projecting course demand. It recalculates the displayed semester totals. Explicit `--requests` runs use their supplied registrations instead of these major totals. The historical source CSV under `extra information/student_numbers/` is kept as reference. Update the compatibility table when introducing a new room type.

Turning off a course removes its projected sections from the next normal intake-based run. It does not erase the course from the degree plan: prerequisites and student progression still use the full curriculum. A section-list JSON supplied with `--input` uses its own room inventory and capacities. Intake forecasts use the project room settings. The course switches do not filter a `--fixed-sections` run, which schedules the section list explicitly supplied as input.

Saving a CSV does not update the existing timetable. The next run you start will use the new values and write its effective input to `the private run directory as input_snapshot.json`.

## Department commitments

Edit `operations.json` for the default scenario. For a standalone `--input`, put the same fields at the top level of the input JSON. Use stable section and teacher IDs. The bundled column order preserves the existing edited timetable. The example below illustrates the format with fictitious commitments. Supply the department-approved values for the term.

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
- Graduation projects are split into teams of at most five students. Each team gets one supervisor automatically, chosen from the teachers marked `1` for that project in `teachers/faculty_courses/`. A team counts as one weekly teaching hour, and a teacher supervises at most three teams (fifteen students). Teams are shared as evenly as possible, and the hours count toward base load and weekly limits. If a project has more teams than its marked supervisors can take, the run stops and names the course; mark more supervisors.
- To choose a supervisor yourself, add `{"section_id":"0612490_room_free_1","teacher_id":"T07","weekly_minutes":60}` to `supervision`. Use the activity section ID from the run snapshot. Your rows are kept, count toward the three-team limit, and the remaining teams are assigned automatically. Field training supervision is only counted when listed here. The supervisor appears in both timetable views.
- The timetable covers IT courses only. Courses taught by other departments (science, languages and engineering) are switched off in `courses/All Courses/courses.csv`. The two engineering network labs, `0511336` مختبر شبكات الحاسوب and `0512443` مختبر أمن الشبكات, are taught by IT: they are not in `external.json`, they use IT computer labs, and their teachers are marked in `teachers/faculty_courses/` (initially the teachers of the matching lectures, `0612332` and `0612435`).
- `course_types.json` identifies labs, field training and graduation projects by code. `meeting_patterns.json` supplies estimate pattern IDs. `external.json` holds outside course ownership and inventory, used only if an outside course is switched back on. When inventory is verified, set each relevant room's `capacity_status` and `inventory_status` to `verified`.
- `forecast.json` controls semester count, intake sources, first-term credit range and elective requirements. Adding a cohort year also requires matching intake rows and student settings.
- In `verification`, mark `registrations`, `staff`, `room_requirements`, `meeting_patterns`, `travel`, and `class_sizes` true only after reconciliation. Official release also checks for unresolved audit issues. Courses explicitly approved for unrestricted staffing may be listed under `approved_unrestricted_courses`. Inactive-only qualification mappings fail validation.
- To retain a custom Arabic column order, supply `timetable_columns` as the complete ordered array of the existing CSV headers. Run with a separate output directory to preview the change.
