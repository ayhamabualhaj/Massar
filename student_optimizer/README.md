# Student Schedule Planner

Give the planner the student's major and enrollment history and press **Run**. It picks courses and
sections together from the published college timetable and returns one weekly schedule in Arabic.
A student can leave every setting at its default.
It runs locally using the repository's Python 3.11+ environment and OR-Tools.

## Run

Run the college optimizer first (`college_optimizer/main.py`) so
`massar_data/output/college/timetable.csv` is published. Then, from this folder:

```bash
../.venv/bin/python main.py
```

In PyCharm, click **Run** on the **Student planner** configuration.

### Choose the student

The example students are files in [examples/](examples/); every other student is in
[massar_data/input/students.json](../massar_data/README.md). To choose who to plan for, put the example's file name
(without `.json`) or the student's `student_id` in `"student"` at the top of
[settings.json](settings.json), for example `"student": "03_CS_term1_failed"` or
`"student": "2006_SE_014"`, and press **Run**. For one run, `--student NAME` overrides it, and
`--request FILE` reads a profile from anywhere else. An unknown name lists the example students.
All bundled students are fictional; keep real students' records out of Git.

### The student's own settings

Every student brings their own choices: the `settings` object in their record in
[massar_data/input/students.json](../massar_data/README.md#studentsjson). On the website, the
student enters them and the database sends them with the record. An example file in
`examples/` keeps them under `settings` the same way:

```json
{"program_id": "CS", "previously_enrolled": [],
 "settings": {"difficulty": "easy", "requested_courses": ["0302106"],
              "preferences": [{"kind": "days_off", "days": [5]},
                              {"kind": "time_window", "end": "14:00"}]}}
```

Every field is optional. A student with no `settings` gets the defaults: the `medium` pace,
the load from the year rules, and no extra preferences. `settings.json` only names the student
to plan for. The college's demand and the timetable check ignore these choices: they use only
the major and the record.

- Leave `requested_courses` empty for automatic selection. To require a particular eligible
  course, add its code here. The planner keeps it and fills the rest of the load automatically.
- Courses come in three types. **College** courses are taught by IT, including the two network
  labs. **Related** courses are taught by another faculty for the major: calculus, statistics,
  linear algebra, physics, English for IT and the engineering logic-design courses
  (`outside_department` in `massar_data/input/courses.json`). **University** courses are the university
  requirements and electives. College and related courses have sections in the
  [university timetable](#university-timetable), and the planner fits them into the week.
  University courses are free choices: the planner only says how many of their hours to add,
  without a time or a course name.
- With `credit_limits: null` (the default), the planner sets the load from the student's
  progress. The term limits count every course. The scheduled part is college plus related
  courses; university hours make up the rest.

  | Situation | Whole term (min–max, target) | Scheduled part |
  |---|---|---|
  | First year (under 24 completed hours) | 9–12, 12 | college courses 3–9, target 6; related courses such as calculus only when requested |
  | Regular term, `easy` | 9–12, 12 | college courses 6–12, target 9 |
  | Regular term, `medium` | 13–15, 15 | college courses 6–15, target 12 |
  | Regular term, `hard` | 16–18, 18 | college courses 6–18, target 15 |
  | Final term (`remaining_hours` ≤ 21), `medium` or `hard` | min(9, remaining)–remaining, all remaining | same as the term |
  | Final term, `easy` | 9–12, 12 (fewer if fewer remain) | same as the term |

  In a regular term the level sets the hours; in the first year and the final term it does
  not. The college target leaves room for one 3-hour university course, and related courses
  such as calculus join the scheduled part as the plan needs them. When the courses on offer
  cannot reach the level's minimum, the planner takes what there is and says so.
  The minimum of 9 does not apply when fewer than 9 hours remain. After scheduling, the
  planner says how many university hours bring the term to its target, rounded to whole
  3-hour courses (6 for a typical first year). If the student already knows that number, set
  `outside_hours`, for example `3` for one university course, and the scheduled part becomes
  the rest of the term. To take calculus in the first year, add `"0302106"` to
  `requested_courses`; the college hours stay at their target and the university hours shrink.
  Set `credit_limits` to `{"min": …, "max": …}` to bound the scheduled hours directly instead.
  You can enter a `target_credits` inside the scheduled range (the college range in the first
  year). The planner selects the closest feasible credit total before optimizing the week, and
  the Run console shows the ranges and the rule.
- Optionally list eligible courses under `demanding` and choose a `difficulty` level.

The level sets a regular term's hours (table above) and how the chosen courses fit into the week.

| Level | Regular-term hours | Priorities in order |
|---|---|---|
| `easy` | 9–12 | Shortest possible longest day, spread demanding courses, fewer back-to-back classes |
| `medium` (default) | 13–15 | Aim for days of up to five hours, then fewer campus days and shorter gaps |
| `hard` | 16–18 | Fewest campus days, then shorter gaps, then a shorter longest day |

For Medium, the planner measures each day from the first class start to the last class end.
If a five-hour day is impossible, it minimizes the excess on the longest day.

For more control, add preferences to `settings.preferences`. Set their days, times or
duration and put the most important first; `"enabled": false` keeps one saved but unused. For example, to keep Monday
free and finish by 14:00, enable `days_off` with `[2]` and set the `time_window` end to `"14:00"`.
Remove `start` if mornings are unrestricted. The planner satisfies the enabled preferences
in order as far as the published sections allow, then applies the selected pace to break ties.
All these choices are soft. Course inclusion, clashes and credit checks still apply.

By default, `main.py` rebuilds the [university timetable](#university-timetable) and plans from
it. It saves the chosen student's Arabic timetable in
`massar_data/output/student/schedule.csv` and prints
the full path. Both the command line and the PyCharm run configuration use this location.

| Option | Purpose |
|---|---|
| `--student NAME` | An example from `examples/` or a `student_id` from `massar_data/input/students.json`, overriding `"student"` in settings.json |
| `--request FILE` | A student profile stored somewhere else |
| `--difficulty LEVEL` | Override the level for this run, e.g. `--difficulty easy` |
| `--output FILE` | Export to another CSV, or use a `.json` filename for full option details |

`python -m student_optimizer` is equivalent to `main.py`.

## University timetable

[massar_data/output/university_timetable.csv](../massar_data/output/university_timetable.csv)
is the IT students' timetable for the whole university. It is the same for every student, so
it is built once, right after the college publishes (the root `main.py` runs
`python -m student_optimizer.cli.university`), and every student is planned from it. The
planner and the check rebuild it on their own when it is missing or older than one of its
sources (the college timetable, `outside_sections.json` or `courses.json`). It is built from:

1. **College courses**: every row of `massar_data/output/college/timetable.csv`.
2. **Related courses**: the sections in
   [massar_data/input/outside_sections.json](../massar_data/input/outside_sections.json)
   (see [its format](../massar_data/README.md#outside_sectionsjson)). Their times are
   estimates, marked in the note. Replace them with the sections the science, languages and
   engineering faculties publish; add or remove sections for more or fewer.
   `teaching_location` names the building where the section meets.
3. **University courses**: one row each for `متطلب جامعة إجباري` and `متطلب جامعة اختياري`,
   with no code, time or course name. Students choose these at registration.

A related course with no section in `outside_sections.json` is listed in the Run console as
registered with its own department.

## Request format

Each file in `examples/`, such as the fictional
[00_example_CS.json](examples/00_example_CS.json), contains a major and the outcome
of each previous attempt. The planner reads that major's rules from
`massar_data/input/programs.json`.

```json
{
  "program_id": "CS",
  "previously_enrolled": [
    {"course_code": "0613101", "status": "passed"},
    {"course_code": "0612102", "status": "passed"},
    {"course_code": "0302106", "status": "passed"},
    {"course_code": "0612112", "status": "passed"},
    {"course_code": "0303106", "status": "failed"}
  ]
}
```

- Use `CS`, `CIS`, `AI`, `CYBER` or `SE` for `program_id`. Preserve leading zeros in codes.
  A new student's `previously_enrolled` list is empty.
- A `passed` course earns its credits once and satisfies prerequisites. A `failed` attempt,
  including a course the student withdrew from, earns zero and can be retaken when eligible. Offered retakes come first:
  the planner fits as many as possible before the credit target and the weekly preferences, and
  the Run console says which ones were included or why not. For `in_progress` or
  `unknown` outcomes, the planner waits for confirmation before counting or reselecting
  the course. A confirmed pass takes precedence across multiple attempts.
- Add `remaining_hours` (hours left to graduate, from the registrar) when the student may be
  in their final term. With 21 or fewer remaining, the final-term rule above applies. The
  fictional [11_CIS_last_semester.json](examples/11_CIS_last_semester.json) has 21 hours left.
- If the source already provides a list of confirmed passes, it can use `passed_courses`
  as a shorthand. For minimum-hour rules the default total is the sum of passed courses
  in this degree plan, including university courses. Supply the registrar's `completed_hours`
  when recognized transfer credits or other adjustments affect the total.
- Every strict prerequisite must have a pass. When the plan allows concurrency, a prerequisite
  can also be taken in the same schedule. For example, CS lab `0612118` needs lecture
  `0612117` either passed or selected this term. The planner checks published sections
  and their meeting times before returning the schedule.
- Labs use their own codes. Graduation projects and field training can be published as untimed
  activities. Both count toward credits. Field training must be taken alone and is exempt
  from the term minimum.
- The student's choices go in `settings` (see [The student's own settings](#the-students-own-settings)).
  An older request containing only `courses` and its settings still schedules exactly those courses.

All student settings, requests and results use the following weekday numbers.

| Sunday | Monday | Tuesday | Wednesday | Thursday | Friday | Saturday |
|---|---|---|---|---|---|---|
| 1 | 2 | 3 | 4 | 5 | 6 | 7 |

When reusing a personal settings or request file saved with Monday first, update its numeric
day preferences to this table.
Times accept `"09:00"` or minutes after midnight (540).
The available preference objects are listed below.

| Kind | Additional fields | What the planner minimizes |
|---|---|---|
| `preferred_days` | `days`, e.g. `[1,3,5]` | Class days outside the chosen days |
| `days_off` | `days`, e.g. `[2]` for Monday | Requested days off with any class |
| `fewest_campus_days` | | Days with an in-person meeting |
| `lighter_days` | | Longest span from first class to last class on a day |
| `max_day_span` | `minutes`, e.g. `300` | Minutes by which the longest day exceeds this target |
| `time_window` | `start`, `end`, or both | Class minutes outside the window |
| `short_gaps` | | Total idle minutes between classes on the same day |
| `lunch_break` | `start`, `end`, `minutes` | Days without a continuous break inside the window |
| `fewer_back_to_back` | | Consecutive classes with zero minutes between them |
| `spread_demanding` | | Pairs of marked courses meeting on the same day, counted per day |

For lunch, `minutes` defaults to 30. Online meetings occupy class time and affect preferences.
Only physical meetings count toward campus days. A section's building is its teaching location
(`it_college` by default); travel time between buildings is not modeled.

## Results

Everything the student side writes is in `massar_data/output/`; nothing is written into this
folder. The shared `university_timetable.csv` is described above; the rest is per run:

```
massar_data/output/student/
├── schedule.csv            the chosen student's weekly schedule
├── eligible_courses.csv    why the schedule looks like that
├── timetable_check.csv     every student checked against the timetable (cli.check)
└── course_requests.json    the demand the college reads (cli.demand)
```

A planner run replaces the first two, so switching students never leaves another student's
files behind, and leaves the other two alone. Open `schedule.csv` in Excel or LibreOffice to
see the selected schedule. `eligible_courses.csv` lists every academically eligible course
offered this term, with its name, code, credits, course type, required concurrent courses and
whether it appears in the proposed schedule. Related courses without sections follow, then the
eligible courses with no section this term ("غير مطروحة هذا الفصل": the college set
`"offered": false` or did not open them), then one nameless row for the remaining university
hours. In `schedule.csv`, the suggested university hours appear as one
row with no time or course name. The default run refreshes both files. If no full schedule fits,
the eligibility table still lists the individual offerings. A custom `--output` path exports
only the requested schedule file.

The schedule uses the university's layout: رقم المادة، المادة، الشعبة، المدرس، من، الى،
الايام، القاعة، نوع المتطلب. Each section is one row, with all its days at the same time in
one cell (for example `إثنين،أربعاء`); a section that meets at different times gets one row
per time. `نوع المتطلب` is the course's type in the student's plan, such as `تخصص إجباري`.
Untimed activities come after the timed rows with `-` for times, followed by one row per
3-hour university course (no time or course name) and a closing row with the term's total hours.
When importing the CSV, set **رقم المادة** to text to preserve leading zeros in course codes.
An invalid or infeasible request produces a table with the reason.

Each run atomically replaces its output file. Use `--output /some/folder/options.json` for the
full JSON result, including preference explanations and scores. A `credit_rule` object records the load rule,
the whole-term, scheduled and first-year college ranges and the suggested `university_hours`.
`enrollment.course_types` gives each offered course's type, `outside_eligible_courses` lists
related courses without sections, and `university_hours_available` counts the university hours
the student can still take. For a registration profile, its `enrollment`
object lists academic eligibility, eligible courses offered this term, those not offered
(`not_offered_courses`), concurrent requirements,
earned hours and the reasons other IT courses are unavailable. The Run console also lists
offered eligible courses and any courses that must accompany them. The scheduled courses are in `options[0].sections`. Output files have owner-only
permissions on POSIX. Git ignores `massar_data/output/student/` and local requests.

- Exit 0 / `ok` — one independently checked schedule. The JSON `options` array contains one
  item with the selected sections, Sunday-through-Saturday timetable, campus days and reasons
  for unmet preferences. The top level records `difficulty` and total credits.
  `best_possible` is the best score for that preference alone among schedules at the chosen credit distance.
  Fewer campus days and lighter days are met at their individual minimum. For the other
  preferences, zero means fully met.
- Exit 1 / `infeasible` — no options and a minimum-cardinality set of conflicting course
  codes with an Arabic explanation for a fixed course list. For automatic selection,
  the reason identifies any blocking course requests or explains why the eligible offerings
  cannot make a valid term. The solver supplies an initial conflict, and the planner
  checks smaller sets across the whole request. This extra search can cost more for large
  infeasible requests.
- Exit 2 / `invalid` — an invalid request, credit total or input export, with an error message.
  File access or output errors also exit with 2.

Eligibility reflects the project's transcribed degree plans and the supplied academic record.
Live seats, registration holds, repeat-approval policies and elective quotas require additional
registrar data. The planner produces a proposed schedule and does not register the student.
Existing integrations that already provide an eligibility list can continue using
`eligible_courses` without a `program_id`.

## Every student at once

These two steps use all the students in `massar_data/input/students.json` (today generated test data, see
[massar_data/mock_students/README.md](../massar_data/mock_students/README.md)); `--students FOLDER` reads a folder of student files instead.
The root `main.py` runs them when `demand_source` is `students` in
`massar_data/input/rules.json`; each also runs alone:

```bash
../.venv/bin/python -m student_optimizer.cli.demand    # every student's next-term courses
../.venv/bin/python -m student_optimizer.cli.check    # check the published timetable against them
```

- `demand` writes `massar_data/output/student/course_requests.json` (students with the same
  timetable courses, grouped; the college optimizer reads it from there). Courses not offered
  in `massar_data/input/courses.json` are never chosen.
- `check` plans every student's week with those courses on the published timetable and writes
  `massar_data/output/student/timetable_check.csv`. It reports how many students get their
  full list, which courses stop the rest, and the courses wanted by more students than their
  sections' seats; each student's own course list is in its `wanted_courses` column. It checks
  the timetable as the planner reads it (`massar_data/output/university_timetable.csv`). It exits with 1 when some students cannot get their courses.

## Library and tests

```python
from student_optimizer import load_university_timetable, parse_request, plan, university_timetable

result = plan(load_university_timetable(university_timetable()), parse_request(request_dict))
```

```bash
python -m unittest discover -s tests -v
```

The real-data tests build the university timetable from the reference run's timetable
(`college_optimizer/extra information/college_output/timetable.csv`), so a new college run does
not change them. The other tests generate their data locally.
