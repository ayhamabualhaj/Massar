# Massar

Massar plans college sections, assigns rooms and instructors, and checks student schedules. The published timetable (run #18, December 12, built from the 891 student records) opens **100 sections** against a capacity lower bound of **99**, with every section staffed and zero hard rule violations. Global optimality was unproven.

## Run

Use Python 3.11 or later and select the repository virtual environment (`../.venv`) in PyCharm. Run these commands from `college_optimizer/`. On Linux:

```bash
python -m venv ../.venv
../.venv/bin/python -m pip install -r ../requirements.lock   # the tested versions (optional)
../.venv/bin/python -m pip install -e ..        # the whole project (one pyproject.toml at the top)
../.venv/bin/python ../scripts/college/college_timetable.py --output /tmp/massar-preview
../.venv/bin/python -m unittest discover -s tests -v
```

The tested Linux CPython 3.14.8 environment is pinned in [`requirements.lock`](../requirements.lock) at the top of the project. The CSV exporters use the standard library. OR-Tools itself requires pandas.

Set the college `time_limit_minutes` in [`massar_data/input/limits.json`](../massar_data/README.md#limitsjson) to choose how long Massar can spend preparing and searching for a timetable (15 minutes if it is left out). Use `--seconds 300` for a five-minute override on one run. `--total-seconds` can impose a shorter overall deadline. Writing and checking the completed result take additional time. Input errors are printed with a run location and saved in `error.json`. A successful publication exits with 0. A failed run or blocked publication exits with 2.

## Inputs and rules

- **Labs.** Every lab course (`kind` `lab` in `courses.json`) meets once a week, for one hour, on Tuesday or
  Thursday only (`lab_days` in `data/meeting_patterns.json`). A strict rule: the checker refuses any other day.
  It does not apply to lectures held in a lab room, or to labs another faculty teaches.
- **Weekdays.** Sunday = 0 through Saturday = 6 everywhere: settings, input files and schedule JSON.
  Sunday, Tuesday and Thursday are `[0, 2, 4]`. New snapshots and results declare
  `"day_numbering": "sunday_zero"`. Runs saved with an older numbering (`sunday_first`, 1 = Sunday) keep it in
  their files and are converted when read (`core/shared/weekdays.py`).
- **University data and the college's choices.** Courses, study plans, students, teachers, rooms and the college's rules (term, time limit, fill limits, students per major) come from [`massar_data/input/`](../massar_data/README.md), the folder the database fills; college staff edit their choices in the front end. Check it with `../.venv/bin/python -m massar_data.cli.main check`.
- **Two demand modes.** `demand_source` in `massar_data/input/rules.json` chooses where course demand comes from: `students` (each student's chosen courses) or `forecast` (projected from the students per major). Both start from the same section templates and settings (`data/scheduling.json`) and finish with the same rules, teachers and checks. Each run saves its full derived input as `input_snapshot.json`.
- **Forecast.** Everything only the forecast uses is kept apart, so it can be removed by deleting it: `core/forecast/`, [`adapters/forecast.py`](adapters/forecast.py), `adapters/forecast_reports.py` and `adapters/forecast_groups.py`, `data/forecast/` and `tests/forecast/`, plus the two forecast branches in `adapters/scenario.py` and `adapters/runs.py`. In `core/`, students mode has `core/students/` (the students' course lists turned into demand) and both modes use `core/shared/` (the timetable engine and everything else). `data/forecast/` holds the method (`forecast.json`), the past admissions per major (`intakes.csv`) and each major's saved study plan and paths (`study_plans.json`, reused while the degree plans are unchanged; building them again takes minutes and gives slightly different demand). The student totals are in `massar_data/input/major_students.json`.
- **Course requests.** In `students` mode a run reads `massar_data/output/student/course_requests.json`, which the student side's demand step writes; [`run_college.py`](../scripts/README.md) runs both in order. The run stops when that file is missing or older than the student data.
- **Registrations.** Supply `--requests requests.json`. Each record has a unique opaque `id`, a positive `students` count and a list of `course_codes` strings. Preserve leading zeros. For example, `[{"id":"group-a","students":4,"course_codes":["0612102"]}]`. Field training occupies its own semester. Graduation projects can accompany other courses.
- **Section lists.** Supply `--input input.json --fixed-sections` for an approved list, including explicitly shared classes. Fixed and planning modes accept `--workers`.
- **No manual overrides.** The solver decides every section's time, room and teacher itself. There is no way to pin a section, cap a course, add travel time between buildings or set a teacher's preferred hours.
- **Teacher loads.** The base load and extra hours come from each teacher's record in `massar_data/input/teachers.json`; **base first** and **shared evenly** (every teacher's extra within 3 hours, one section, of the largest) are switched in `massar_data/input/rules.json`. A teacher qualified for fewer hours than their base load is exempt from those two rules and gets no extra. Every timetable is checked against these rules before it is published.
- **Graduation projects** are split into teams of at most five students. After solving, each team gets one supervisor from the teachers who list that project in their `courses`. A team counts as one weekly teaching hour, and a teacher supervises at most three teams. If a project has more teams than its supervisors can take, the run stops and names the course; mark more supervisors.
- **Outside courses.** The college optimizer plans only the courses the college schedules itself (`scheduled_by_college` in `massar_data/input/courses.json`). Courses taught by other faculties (science, languages, engineering) are not part of it at all; the student planner places them in each student's week from `massar_data/input/outside_sections.json`.
- **Turning off a course** (`offered` false) removes its sections from the next run. It stays in the degree plan, so prerequisites and student progression still use the full curriculum. A `--fixed-sections` run schedules exactly the list it is given.

## Output, recovery and replay

The default planning export is `massar_data/output/college/timetable.csv` (with `courses_not_offered.csv` and `timetable.json`, both in one file with IDs for the backend, next to it). New default run archives and detailed reports go under `$XDG_STATE_HOME/massar` (normally `~/.local/state/massar`). Set `MASSAR_STATE_DIR` to choose private storage for this checkout. For an explicit external `--output /path/name` with no state override, the run store is `/path/extra information/name/`. Outputs inside the checkout and explicit state overrides use the private store. For registrations, choose a restricted directory. New files are created with owner-only permissions on POSIX systems. Operators control access, backups and retention of copies outside Massar.

Each run has its own snapshot, result, reports and file checksums. Publication uses a filesystem lock and recovery journal. Readers that need a consistent set of files should read `PUBLISHED_RUN.txt` once and open the corresponding `runs/<id>/` directory. A failed or unverified run cannot replace the active schedule. An existing timetable that differs from its previous archived export requires `--replace-edited`, and so does a timetable this computer never published (a new clone). The run checks this before it searches.

After every run, each section moves to the smallest free room that fits it; its time, teacher and students stay the same, and the new rooms pass the same check. The run prints the section fill (`section_fill` in the result) and writes `courses_not_offered.csv` next to `timetable.csv`: every course the college schedules with no section this term, with the students who asked for it and the reason: `عدد طلبة قليل` (closed by `minimum_course_fill_percent`), `لم تتسع لها الجداول` (requested, but every student missed it), `لا يوجد طلبة` (nobody needs it this term) or `غير مفعّلة` (`offered` is false).

Saving an input file does not change the published timetable. The next run uses the new values and saves its effective input as `input_snapshot.json` in its run folder.

Runs are stored outside the repository, so a fresh clone has none; tests there use the copy in `extra information/college_output/`. After publishing a timetable you intend to commit, update that copy with `.venv/bin/python scripts/college/refresh_reference.py` (it refuses if the published run did not produce the current `massar_data/output/college/timetable.csv`).

Use `--seed-run PATH_TO_ARCHIVED_RUN` to start section planning from an earlier validated run. Massar checks the seed against current demand and constraints. For exact reuse, `--reuse-exact` revalidates the matching saved input and assignments. New searches use a wall-clock budget by default. For repeatable fresh searches under a pinned runtime, use `--deterministic-work N` for one worker and a deterministic CP-SAT work limit per phase, including study-plan generation. This mode ignores prior hints. Run metadata includes a source fingerprint and runtime versions. Resource exhaustion can still interrupt a run.

## Project files

- [Scenario preparation](adapters/scenario.py), [solver](core/shared/scheduling/solver.py), [independent timetable checks](core/shared/scheduling/checker.py), and [run storage and publishing](adapters/runs.py).
- `data/massar_section_templates.json` contains the historical teaching templates; every section is built from them (meeting pattern, room type, solver weights). `data/scheduling.json` names the templates and holds the courses with estimated meeting times and the search settings (the elective hours every degree needs are in `massar_data/input/programs.json`); `data/meeting_patterns.json` holds the weekly patterns by credit hours and the lab days.
- Where today's values in `massar_data/input/` came from: they were exported on 2026-12-12 and 2026-12-14 from the old `settings/` CSV files, the course types and the degree plans. Course rooms follow where each course met in the real schedule; teachers and their first course choices come from that schedule (reasons in `extra information/teatchers/faculty_course_choices.csv`); course names come from the degree plans.
- `extra information/` contains everything kept for history, not read by the program: bundled historical outputs, university schedule references, regression fixtures, the photographed degree plans (`course_requirements/`), the lab inventory (`university_lab_inventory.csv`) and the old run guides (`docs/`).
