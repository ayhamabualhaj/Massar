# Student Schedule Planner

Give the planner the student's major and enrollment history and press **Run**. It picks courses and
sections together from the published college timetable and returns one weekly schedule in Arabic.
A student can leave every setting at its default.
It runs locally using the repository's Python 3.11+ environment and OR-Tools.

## Run

Run the college optimizer first (`college_optimizer/main.py`) so a timetable is published.
Then, from this folder:

```bash
../.venv/bin/python main.py
```

In PyCharm, click **Run** on the **Student planner** configuration.

### Choose the student

Each student is one file in [students/](students/). To choose who to plan for, put the file name
(without `.json`) in `"student"` at the top of [settings.json](settings.json), for example
`"student": "03_CS_term1_failed"`, and press **Run**. For one run, `--student NAME` overrides
it, and `--request FILE` reads a profile from anywhere else. An unknown name lists the available
students. The bundled students are fictional; keep real students' files out of Git.

### Choose the settings before running

Open [settings.json](settings.json) if you want to customize the schedule.

- Leave `requested_courses` empty for automatic selection. To require a particular eligible
  course, add its code here. The planner keeps it and fills the rest of the load automatically.
- The default credit range is 12–18. With `target_credits: null`, the planner aims for the
  midpoint (15 credits by default, rounded down for an odd sum). You can enter a target
  inside the range. It selects the closest feasible credit total before optimizing the week.
- Optionally list eligible courses under `demanding` and choose a `difficulty` level.

The level describes how the chosen courses fit into the week.

| Level | Priorities in order |
|---|---|
| `easy` | Shortest possible longest day, spread demanding courses, fewer back-to-back classes |
| `medium` (default) | Aim for days of up to five hours, then fewer campus days and shorter gaps |
| `hard` | Fewest campus days, then shorter gaps, then a shorter longest day |

For Medium, the planner measures each day from the first class start to the last class end.
If a five-hour day is impossible, it minimizes the excess on the longest day.

For more control, change `enabled` to `true` on any preference in the file. Set its days,
times or duration and put the most important preference first. For example, to keep Monday
free and finish by 14:00, enable `days_off` with `[2]` and set the `time_window` end to `"14:00"`.
Remove `start` if mornings are unrestricted. The planner satisfies the enabled preferences
in order as far as the published sections allow, then applies the selected pace to break ties.
All these choices are soft. Course inclusion, clashes, travel and credit checks still apply.

`main.py` finds the active publication automatically, preferring an official release. It saves the Arabic timetable in `student_optimizer/output/schedules.csv` and prints
the full path. Both the command line and the PyCharm run configuration use this location.

| Option | Purpose |
|---|---|
| `--student NAME` | A student from `students/`, overriding `"student"` in settings.json |
| `--request FILE` | A student profile stored somewhere else |
| `--settings FILE` | Use a different settings file for this run |
| `--difficulty LEVEL` | Override the level for this run, e.g. `--difficulty easy` |
| `--run PATH` | A specific publication directory, archived `runs/<id>/` directory or `result.json` |
| `--college PATH` | Degree plans and settings matching that run (default: `../college_optimizer`) |
| `--output FILE` | Export to another CSV, or use a `.json` filename for full option details |

The publication is found in `$MASAR_STUDENT_RUN` if set; otherwise in Masar's private store,
`$MASAR_STATE_DIR` or `~/.local/state/masar/<checkout key>/`. `python -m student_planner`
is equivalent to `main.py`.

## Request format

Each file in `students/`, such as the fictional
[00_example_CS.json](students/00_example_CS.json), contains a major and the outcome
of each previous attempt. The planner reads that major's rules from
`college_optimizer/course_requirements/five_majors_degree_plans.json`.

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
- A `passed` course earns its credits once and satisfies prerequisites. A `failed` or
  `withdrawn` attempt earns zero and can be retaken when eligible. Offered retakes come first:
  the planner fits as many as possible before the credit target and the weekly preferences, and
  the Run console says which ones were included or why not. For `in_progress` or
  `unknown` outcomes, the planner waits for confirmation before counting or reselecting
  the course. A confirmed pass takes precedence across multiple attempts.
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
- For a one-student override, use a separate settings file with `--settings FILE`. Personal
  settings in the profile also override shared defaults. An older request containing only
  `courses` and its settings still schedules exactly those courses.

All student settings, requests and results use the following weekday numbers.

| Sunday | Monday | Tuesday | Wednesday | Thursday | Friday | Saturday |
|---|---|---|---|---|---|---|
| 1 | 2 | 3 | 4 | 5 | 6 | 7 |

When reusing a personal settings or request file saved with Monday first, update its numeric
day preferences to this table. The loader converts older college publications automatically.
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
Only physical meetings count toward campus days. Between consecutive physical stops on the same
day, the planner compares elapsed minutes with the configured directional building travel time.
The room building, course building rule and section teaching location supply the building in
that order. Masar's default building is `it_college`; a missing route has a zero-minute buffer.
The current college travel table is empty.

## Results

Open `output/schedules.csv` in Excel or LibreOffice to see the selected schedule.
Beside it, `output/eligible_courses.csv` lists every academically eligible course offered
this term, with its name, code, credits, required concurrent courses and whether it appears
in the proposed schedule. The default run refreshes both files. If no full schedule fits,
the eligibility table still lists the individual offerings. A custom `--output` path exports
only the requested schedule file.

Each meeting has its own row, with the day, start and end times, course code and
name, section, delivery type, room and teacher. Untimed activities appear after the meetings.
When importing the CSV, set **رقم المادة** to text to preserve leading zeros in course codes.
An invalid or infeasible request produces a table with the reason.

Each run atomically replaces its output file. Use `--output output/options.json` for the
full JSON result, including preference explanations and scores. For a registration profile, its `enrollment`
object lists academic eligibility, eligible courses offered this term, concurrent requirements,
earned hours and the reasons other IT courses are unavailable. The Run console also lists
offered eligible courses and any courses that must accompany them. The scheduled courses are in `options[0].sections`. Output files have owner-only
permissions on POSIX. Git ignores the default output folder and local requests.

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

## Library and tests

```python
from student_planner import load_timetable, parse_request, plan

result = plan(load_timetable(run_path), parse_request(request_dict))
```

```bash
python -m unittest discover -s tests -v
```

The real-data smoke test uses `MASAR_STUDENT_RUN` if set, then a unique active publication
under the local state directory, then the bundled historical result. The other tests generate
their data locally.
