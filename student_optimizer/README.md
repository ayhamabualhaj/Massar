# Student Schedule Planner

Choose courses and rank two preferences. The planner reads a validated college timetable,
selects one published section for each course, and returns up to three weekly schedules in Arabic.
It runs locally using the repository's Python 3.11+ environment and OR-Tools.

## Run

Run the college optimizer first (`college_optimizer/main.py`) so a timetable is published.
Then, from this folder:

```bash
../.venv/bin/python main.py
```

In PyCharm, use the **Student planner** run configuration.

`main.py` finds the active publication automatically, preferring an official release. It uses
`request.json` in the current folder if there is one, and the bundled `example.request.json`
otherwise. It prints which files it used and writes `options.json` in the current folder.

| Option | Purpose |
|---|---|
| `--request FILE` | The student's request |
| `--run PATH` | A specific publication directory, archived `runs/<id>/` directory or `result.json` |
| `--college PATH` | Degree plans and settings matching that run (default: `../college_optimizer`) |
| `--output FILE` | Where to write the options (default: `options.json`) |

The publication is found in `$MASAR_STUDENT_RUN` if set; otherwise in Masar's private store,
`$MASAR_STATE_DIR` or `~/.local/state/masar/<checkout key>/`. `python -m student_planner`
is equivalent to `main.py`.

## Request format

This fictional request is included in `example.request.json`.

```json
{
  "courses": ["0302131", "0612112", "0612222", "0612312"],
  "demanding": ["0302131", "0612312"],
  "credit_limits": {"min": 12, "max": 18},
  "preferences": [
    {"kind": "fewest_campus_days"},
    {"kind": "spread_demanding"}
  ]
}
```

- `courses` is a nonempty array of distinct, required course codes. Keep leading zeros.
  Request lectures and labs separately using their own codes. An unoffered course produces
  a named conflict.
- Graduation projects and field training have no class times. When the published plan offers
  them, they are included in every option with no meetings and count toward credits. They never
  affect clashes, travel or preferences. Field training must be the only course in a request;
  its semester is exempt from the minimum credit limit.
- `credit_limits` defaults to 12–18 inclusive. Set both limits to the applicable term policy.
  Credits come from the degree plan. A request outside the range returns an input error.
- `demanding` is an optional subset of `courses`, marked by the student.
- `preferences` contains two different kinds in priority order. A one-unit improvement in the
  first always wins over any improvement in the second. Neither can make a request infeasible.

Days use Monday = 1 through Sunday = 7. Times use minutes after midnight (09:00 = 540).
The available preference objects are listed below.

| Kind | Additional fields | What the planner minimizes |
|---|---|---|
| `preferred_days` | `days`, e.g. `[7,2,4]` | Class days outside the chosen days |
| `days_off` | `days`, e.g. `[1]` | Requested days off with any class |
| `fewest_campus_days` | | Days with an in-person meeting |
| `lighter_days` | | Longest span from first class to last class on a day |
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

The CLI prints an Arabic summary and atomically replaces `options.json` in the working
directory. The output has owner-only permissions on POSIX. Keep requests and options in a
private directory. Local filenames `request.json`, `*.private.json` and `options.json` are
ignored by Git in this project. The planner needs no student name, ID or transcript.

- Exit 0 / `ok` — one to three schedules. Each includes selected sections, a chronological
  timetable ordered Sunday through Saturday, total credits at the top level, campus days,
  and an explanation of each unmet preference. Options 2 and 3 compare each preference with
  option 1 (`option_1_penalty`, `compared_to_option_1`: `same`, `better` or `worse`). An option
  that does worse than option 1 on the first preference has `worse_on_first_preference: true`
  and a title that starts with a warning, e.g. "5 أيام بدلاً من 3 أيام". Penalties use the units in the table.
  `best_possible` is the best score for that preference alone across all feasible schedules.
  Fewer campus days and lighter days are met at their individual minimum. For the other
  preferences, zero means fully met.
- Exit 1 / `infeasible` — no options and a minimum-cardinality set of conflicting course
  codes with an Arabic explanation. The solver supplies an initial conflict, and the planner
  checks smaller sets across the whole request. This extra search can cost more for large
  infeasible requests.
- Exit 2 / `invalid` — an invalid request, credit total or input export, with an error message.
  File access or output errors also exit with 2.

Every returned schedule passes a separate hard-rule checker. Each alternative differs from
every earlier one in its campus days or in at least two chosen sections. A unique schedule
therefore appears once. Section size is the faculty's planned headcount. Live seat availability,
enrollment, prerequisites, teacher preferences and course recommendations are outside v1.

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
