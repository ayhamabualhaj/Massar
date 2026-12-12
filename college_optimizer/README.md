# Massar

Massar plans college sections, assigns rooms and instructors, and checks student schedules. The bundled five-major forecast estimates demand for 891 students. Its saved November 22 run opened **115 timed sections** against a capacity lower bound of **109**, with teacher constraints enabled and zero modeled violations. Global optimality was unproven. The checked-in timetable retains its edited column order.

## Run

Use Python 3.11 or later and select the repository virtual environment (`../.venv`) in PyCharm. Run these commands from `college_optimizer/`. On Linux:

```bash
python -m venv ../.venv
../.venv/bin/python -m pip install -r requirements.txt
../.venv/bin/python -m pip install -e ..        # the whole project (one pyproject.toml at the top)
../.venv/bin/python main.py --output /tmp/massar-preview
../.venv/bin/python -m unittest discover -s tests -v
```

The tested Linux CPython 3.14.8 environment is pinned in `requirements-py314.lock`. The CSV exporters use the standard library. OR-Tools itself requires pandas.

Set `time_limit_minutes` in [settings/rules.csv](settings/rules.csv) to choose how long Massar can spend preparing and searching for a timetable (15 minutes if it is left out). Use `--seconds 300` for a five-minute override on one run. `--total-seconds` can impose a shorter overall deadline. Writing and checking the completed result take additional time. Input errors are printed with a run location and saved in `error.json`. A successful publication exits with 0. A failed run or blocked publication exits with 2.

## Inputs and rules

- **Weekdays.** Use Sunday = 1 through Saturday = 7 in settings and schedule JSON.
  Sunday, Tuesday and Thursday are `[1, 3, 5]`. New snapshots and results declare
  `"day_numbering": "sunday_first"`. Archived Massar runs retain their original encoding.
- **University data.** Courses, study plans, students, teachers and rooms come from [`massar_input/data/`](../massar_input/README.md), the folder the university database fills. Check it with `../.venv/bin/python -m massar_input check`.
- **Forecast.** Edit the files in `settings/`: the current term and the student totals. The forecast method itself is in `data/forecast.json`. The bundled `data/massar_data_v2.json` supplies a reference snapshot and validated study-plan cache. New runs save their derived inputs separately.
- **Registrations.** Supply `--requests requests.json`. Each record has a unique opaque `id`, a positive `students` count and a list of `course_codes` strings. Preserve leading zeros. For example, `[{"id":"group-a","students":4,"course_codes":["0612102"]}]`. Field training occupies its own semester. Graduation projects can accompany other courses.
- **Section lists.** Supply `--input input.json --fixed-sections` for an approved list, including explicitly shared classes. Fixed and planning modes accept `--workers`. Use the input's own operational settings with a standalone section list.
- **Operational rules.** Staff can specify confirmed external offerings, time, room and teacher commitments, class caps, building travel times, daily teaching and span limits, teacher preferences, and supervision credits. None are set by default; they go in an optional `settings/operations.json`. See [department settings and examples](settings/README.md).
- **Official release.** `--official` checks the data-quality audit, verified inputs, registration coverage, confirmed outside placements and activity supervision. It uses a separate default output, `massar_official_output/timetable.csv`. Supply authoritative term data and verification for the checks listed in the settings guide. An unverified forecast can be used for planning.

## Output, recovery and replay

The default planning export is `massar_v2_output/timetable.csv`. New default run archives and detailed reports go under `$XDG_STATE_HOME/massar` (normally `~/.local/state/massar`). Set `MASSAR_STATE_DIR` to choose private storage for this checkout. For an explicit external `--output /path/name` with no state override, the run store is `/path/extra information/name/`. Outputs inside the checkout and explicit state overrides use the private store. For registrations, choose a restricted directory. New files are created with owner-only permissions on POSIX systems. Operators control access, backups and retention of copies outside Massar.

Each run has its own snapshot, result, reports and file checksums. Publication uses a filesystem lock and recovery journal. Readers that need a consistent set of files should read `PUBLISHED_RUN.txt` once and open the corresponding `runs/<id>/` directory. A failed or unverified run cannot replace the active schedule. An existing timetable that differs from its previous archived export requires `--replace-edited`. Save intended changes as commitments or set `timetable_columns` before replacing it.

Use `--seed-run PATH_TO_ARCHIVED_RUN` to start section planning from an earlier validated run. Massar checks the seed against current demand and constraints. For exact reuse, `--reuse-exact` revalidates the matching saved input and assignments. New searches use a wall-clock budget by default. For repeatable fresh searches under a pinned runtime, use `--deterministic-work N` for one worker and a deterministic CP-SAT work limit per phase, including study-plan generation. This mode ignores prior hints. Run metadata includes a source fingerprint and runtime versions. Resource exhaustion can still interrupt a run.

## Project files

- [Scenario preparation](massar/adapters/scenario.py), [solver](massar/core/scheduling/solver.py), [independent timetable checks](massar/core/scheduling/checker.py), and [publishing](massar/adapters/reports/output.py).
- `data/massar_section_templates.json` contains the historical teaching templates; `data/massar_data_v2.json` is the base scheduling input (time patterns, room types, solver weights, saved study plans).
- `data/` also holds the fixed course data the department rarely changes: `external.json` (the estimated rooms of other faculties), `meeting_patterns.json` (meeting patterns for courses with no known hours) and `forecast.json` (the intake forecast method).
- `extra information/` contains everything kept for history, not read by the program: bundled historical outputs, university schedule references, regression fixtures, the photographed degree plans (`course_requirements/`), the lab inventory (`university_lab_inventory.csv`) and the old run guides (`docs/`). One file in it is a live input: the intake source referenced by `data/forecast.json`.
