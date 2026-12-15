# Massar

This repository is one project in three folders:

- **[college_optimizer/](college_optimizer/README.md)** is the faculty timetabler. It plans sections and assigns times, rooms and teachers for the IT college, then publishes a checked timetable.
- **[student_optimizer/](student_optimizer/PLAN.md)** is the student schedule planner (planned). Each student gets a few clash-free weekly schedules built from the published college timetable, ranked by the student's own preferences.

The student planner only reads the college optimizer's published output and settings. It never changes them.

- **[massar_input/](massar_input/README.md)** is the university's data (courses, study plans, students, teachers, rooms) in `massar_input/data/`, and the code that defines and checks its format. Both optimizers read the data only through it. Its README and JSON Schemas are the contract with the university database: they say exactly what the database must send. Check the data with `.venv/bin/python -m massar_input check`.

Both projects use the virtual environment at `.venv/` in this folder. Each has a `main.py`. Run either one from this folder:

```bash
.venv/bin/python main.py                              # both: publish the timetable, then plan the student
cd college_optimizer && ../.venv/bin/python main.py   # only build and publish the college timetable
cd student_optimizer && ../.venv/bin/python main.py   # only plan a student's week from it
```

The root `main.py` runs the college optimizer and, when it succeeds, the student planner for
the student chosen in `student_optimizer/settings.json`. With `demand_source` set to `students` in
`massar_input/data/rules.json`, it first chooses every student's courses from the
student records, builds the timetable from them, and checks every student against it. The college solver can take up to
`time_limit_minutes` in `massar_input/data/rules.json`. To try another student without
re-solving the college timetable, run the student planner alone.

In PyCharm, use the **Massar (college + student)** run configuration for both, or
**College optimizer** and **Student planner** for one step.

## How the code is organized

All three packages (`massar_input`, `college_optimizer`, `student_planner` in
`student_optimizer/`) use the same folders:

| Folder | What goes in it |
|---|---|
| `core/` | the logic: demand, sections, the solver, the checks. It takes data and returns data. In `college_optimizer`, it has three folders: `forecast/` and `students/` for the two demand modes, `shared/` for everything both use. |
| `models/` | the shapes of the data: courses, rooms, sections, timetables, the input contract. |
| `adapters/` | everything that reads or writes outside data: `massar_input/data/` (the FastAPI later), the college's own files (`college_optimizer/data/`), past runs, the result files and reports. |
| `cli/` | the commands: what `main.py` and `python -m ...` run. |

The rule: `core/` and `models/` never read or write a file. They get their data from
`adapters/`, and `cli/` connects them. So when the university data comes from
the FastAPI instead of files, only `adapters/` changes.

`adapters/scenario.py` in the college optimizer is where the input is put together: it reads
the files through the other adapters and passes the data to `core/`.

The project is described by one `pyproject.toml` at the top: its dependencies, and its three
packages (`massar_input`, `college_optimizer`, `student_planner` in
`student_optimizer/`). Install it once with `.venv/bin/python -m pip install -e .`.
[`requirements.lock`](requirements.lock) pins the exact versions tested on Linux with CPython
3.14.8; install them first with `.venv/bin/python -m pip install -r requirements.lock` to get
the same environment.
