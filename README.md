# Massar

This repository is one project in five folders:

- **[college_optimizer/](college_optimizer/README.md)** is the faculty timetabler. It plans sections and assigns times, rooms and teachers for the IT college, then publishes a checked timetable.
- **[student_optimizer/](student_optimizer/README.md)** is the student schedule planner. Each student gets one clash-free weekly schedule built from the published college timetable, arranged by the student's own preferences.

The student planner only reads the college optimizer's published output and settings. It never changes them.

- **[exam_optimizer/](exam_optimizer/README.md)** is the exam planner. It plans the exams of the college's courses for one profile (midterm or final) in `massar_data/input/exams.json`: computer exams in labs, paper exams in classrooms, and during midterms only the rooms with no lecture, with no student sitting two exams at once, and writes them to `massar_data/output/exam/`.

- **[massar_data/](massar_data/README.md)** holds what goes in and what comes out. `massar_data/input/` is the university's data (courses, study plans, students, teachers, rooms), with the code that defines and checks its format; all three planners read the data only through it. `massar_data/output/` is what they publish: the college timetable in `output/college/` (`timetable.csv`, `courses_not_offered.csv`), the university timetable `output/university_timetable.csv` (the college timetable plus the other faculties' sections, built once and shared by every student), and, in `output/student/`, the chosen student's `student_schedule.csv` and `eligible_courses.csv`, every student's confirmed courses (`confirmed_courses.csv`) and the course demand built from the student records (`course_requests.json`), which the college reads in students mode. Each optimizer writes only into its own `output/` folder and reads only from the other's. Its README and JSON Schemas are the contract with the university database: they say exactly what the database must send. Check the data with `.venv/bin/python -m massar_data check`.

- **[pipeline/](pipeline/README.md)** runs the steps in the right order with one command. It only starts them: the data moves through `massar_data`.

The three planners share the virtual environment at `.venv/` in this folder. Each folder has its own `main.py`. Run them from this folder:

```bash
.venv/bin/python pipeline/main.py                         # publish the college and university timetables
.venv/bin/python pipeline/main.py --student 2004_AI_004   # ... then plan that student
.venv/bin/python pipeline/main.py --exams midterm         # ... then plan that exam profile
cd college_optimizer && ../.venv/bin/python main.py   # only build and publish the college timetable
cd student_optimizer && ../.venv/bin/python main.py   # only plan a student's week from it (add --student ID)
cd exam_optimizer && ../.venv/bin/python main.py --profile midterm   # only plan the exams
```

On a new clone (or after someone edits `timetable.csv` by hand) the college optimizer stops at
the start, because the existing timetable was not published on this computer. Add
`--replace-edited` to let the run replace it.

`pipeline/main.py` runs the college optimizer and, when it succeeds and a student is given
with `--student 2004_AI_004`, the student planner for that student. A wrong student or profile name stops it before the first step. With `demand_source` set to `students` in
`massar_data/input/rules.json`, it first chooses every student's courses from the
student records, builds the timetable from them, and confirms every student's courses against it. The college optimizer run alone never starts the demand step: it reads the saved `course_requests.json`, and stops when that file is missing or older than the student data. The college solver can take up to
`time_limit_minutes` in `massar_data/input/rules.json`. To try another student without
re-solving the college timetable, run the student planner alone.

In PyCharm, use the **Massar (college + student)** run configuration for both (its script is `pipeline/main.py`), or
**College optimizer** and **Student planner** for one step. The student is set in the
configuration's Parameters (`--student 2004_AI_004`): change it in *Run ▸ Edit Configurations…*.

## How the code is organized

These four packages (`massar_data`, `college_optimizer`, `student_optimizer`, `exam_optimizer`) use the same
folders, directly inside the package folder:

| Folder | What goes in it |
|---|---|
| `core/` | the logic: demand, sections, the solver, the checks. It takes data and returns data. In `college_optimizer`, it has three folders: `forecast/` and `students/` for the two demand modes, `shared/` for everything both use. |
| `models/` | the shapes of the data: courses, rooms, sections, timetables, the input contract. |
| `adapters/` | everything that reads or writes outside data: `massar_data/input/` (the FastAPI later), the college's own files (`college_optimizer/data/`), past runs, the result files and reports. |
| `cli/` | the commands: what `main.py` and `python -m ...` run. |

The rule: `core/` and `models/` never read or write a file. They get their data from
`adapters/`, and `cli/` connects them. So when the university data comes from
the FastAPI instead of files, only `adapters/` changes.

`adapters/scenario.py` in the college optimizer is where the input is put together: it reads
the files through the other adapters and passes the data to `core/`.

The project is described by one `pyproject.toml` at the top: its dependencies, and its five
packages (`massar_data`, `college_optimizer`, `student_optimizer`, `exam_optimizer`, `pipeline`). Install it once with `.venv/bin/python -m pip install -e .`.
[`requirements.lock`](requirements.lock) pins the exact versions tested on Linux with CPython
3.14.8; install them first with `.venv/bin/python -m pip install -r requirements.lock` to get
the same environment.
