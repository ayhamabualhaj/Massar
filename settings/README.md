# Editable scheduling settings

Edit these CSV files in PyCharm or a spreadsheet and save them before **you** run `main.py`:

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
- `teachers/qualifications.csv`: which teachers may teach each course, one row per course and teacher. Columns: course code and name, teacher ID and name (must match `teachers.csv`), and `source`: `real schedule` rows list who taught the course in the real schedule; `added: same department (to check)` rows were added so the 15-hour limit can be met, giving the only two teachers of some courses same-department colleagues. Review and delete any wrong added rows. **A course with no rows may be taught by any active teacher**; the run reports these courses. Courses taught outside IT (mathematics, English, engineering) need no IT teacher.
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
    "0612102": {"building": "IT", "section_cap": 40}
  },
  "commitments": [
    {"section_id": "CALC-A", "course_code": "0302106", "section_number": 1,
     "days": [1, 3], "duration": 90, "start": 510, "room_id": "EXT_SCIENCE_1"},
    {"section_id": "DM-A", "course_code": "0612102", "teacher_id": "T01"}
  ],
  "travel_minutes": {"Science": {"IT": 15}, "IT": {"Science": 15}},
  "teacher_policies": {
    "T01": {"max_daily_minutes": 300, "max_daily_span": 420, "idle_weight": 2,
            "preferred_start": 510, "preferred_end": 900, "preference_weight": 1}
  },
  "supervision": []
}
```

- Times are minutes from midnight. Day 1 is Monday and day 7 is Sunday. External fixed courses need one complete commitment per offered section. Commitments may provide `pattern_id` in place of `days` and `duration`. A fixed-list commitment identifies an existing section. In planning mode a commitment reserves an opened section whenever its course has demand. A room or instructor lock must be compatible with the source course.
- To bind rooms to buildings, append the optional `building` column to `rooms.csv` and set `building` in external room records. The optional `capacity_status` column records a verified seat count. Sections use rooms in their assigned building.
- Travel entries are directional. They apply to in-person meetings in the configured course buildings. Set both directions where required. An unspecified route has a zero-minute buffer. Online meetings carry no building travel requirement.
- Set section caps per course, including online courses. Room capacity continues to constrain physical sections. Daily staff limits are hard constraints. Idle and out-of-preference minutes are weighted during preference optimization.
- Assign a room-free activity supervisor with `{"section_id":"0612490_room_free_1","teacher_id":"T01","weekly_minutes":30}` in `supervision`. Use the actual activity section ID from the snapshot and the department's approved weekly credit. The credit counts toward base load and weekly limits. The supervisor appears in both timetable views.
- `course_types.json` identifies labs, field training and graduation projects by code. `meeting_patterns.json` supplies estimate pattern IDs. `external.json` holds outside course ownership and inventory. When inventory is verified, set each relevant room's `capacity_status` and `inventory_status` to `verified`.
- `forecast.json` controls semester count, intake sources, first-term credit range and elective requirements. Adding a cohort year also requires matching intake rows and student settings.
- In `verification`, mark `registrations`, `staff`, `room_requirements`, `meeting_patterns`, `travel`, and `class_sizes` true only after reconciliation. Official release also checks for unresolved audit issues. Courses explicitly approved for unrestricted staffing may be listed under `approved_unrestricted_courses`. Inactive-only qualification mappings fail validation.
- To retain a custom Arabic column order, supply `timetable_columns` as the complete ordered array of the existing CSV headers. Run with a separate output directory to preview the change.
