# Massar

This repository is one project in five folders:

- **[college_optimizer/](college_optimizer/README.md)** is the faculty timetabler. It plans sections and assigns times, rooms and teachers for the IT college, then publishes a checked timetable.
- **[student_optimizer/](student_optimizer/README.md)** is the student schedule planner. Each student gets one clash-free weekly schedule built from the published college timetable, arranged by the student's own preferences.

The student planner only reads the college optimizer's published output and settings. It never changes them.

- **[exam_optimizer/](exam_optimizer/README.md)** is the exam planner. It plans the exams of the college's courses for one profile (midterm or final) in `massar_data/input/exams.json`: computer exams in labs, paper exams in classrooms, and during midterms only the rooms with no lecture, with no student sitting two exams at once, and writes them to `massar_data/output/exam/`.

- **[massar_data/](massar_data/README.md)** holds what goes in and what comes out. `massar_data/input/` is the university's data (courses, study plans, students, teachers, rooms), with the code that defines and checks its format; all three planners read the data only through it. `massar_data/output/` is what they publish: the college timetable in `output/college/` (`timetable.csv`, `courses_not_offered.csv`), the university timetable `output/university_timetable.csv` (the college timetable plus the other faculties' sections, built once and shared by every student), and, in `output/student/`, the chosen student's `student_schedule.csv` and `student_schedule.json`, every student's confirmed courses (`confirmed_courses.csv`) and the course demand built from the student records (`course_requests.json`), which the college reads in students mode. Each optimizer writes only into its own `output/` folder and reads only from the other's. Its README and JSON Schemas are the contract with the university database: they say exactly what the database must send. Check the data with `.venv/bin/python -m massar_data.cli.main check`.

- **[scripts/](scripts/README.md)** holds every file you run, in one folder per job: `college/`, `student/` and `exam/`. They only start the work: the data moves through `massar_data`.

Everything shares the virtual environment at `.venv/` in this folder. Run the scripts from this folder:

```bash
.venv/bin/python scripts/college/run_college.py                          # build the college and university timetables
.venv/bin/python scripts/student/run_student.py    # plan the student in massar_data/input/student.json
.venv/bin/python scripts/exam/run_exam.py --profile midterm              # plan the exams
```

On a new clone (or after someone edits `timetable.csv` by hand) the college optimizer stops at
the start, because the existing timetable was not published on this computer. Add
`--replace-edited` to `run_college.py` to let the run replace it.

With `demand_source` set to `students` in `massar_data/input/rules.json`, `run_college.py` first chooses
every student's courses from the student records, then builds the timetable from them.
`college_timetable.py` run alone never starts that step: it reads the saved `course_requests.json`, and
stops when the file is missing or older than the student data. The college solver can take up to
its `time_limit_minutes` in `massar_data/input/limits.json`, which holds the cores, RAM and time of all three optimizers. The student and exam scripts use the published timetable and
do not start the college.

In PyCharm, make one run configuration for each of the three scripts above, with its options in
*Parameters* (for example `--student 2004_AI_004`).

## How the code is organized

These four packages (`massar_data`, `college_optimizer`, `student_optimizer`, `exam_optimizer`) use the same
folders, directly inside the package folder:

| Folder | What goes in it |
|---|---|
| `core/` | the logic: demand, sections, the solver, the checks. It takes data and returns data. In `college_optimizer`, it has three folders: `forecast/` and `students/` for the two demand modes, `shared/` for everything both use. |
| `models/` | the shapes of the data: courses, rooms, sections, timetables, the input contract. |
| `adapters/` | everything that reads or writes outside data: `massar_data/input/` (the FastAPI later), the college's own files (`college_optimizer/data/`), past runs, the result files and reports. |

The rule: `core/` and `models/` never read or write a file. They get their data from
`adapters/`, and the files in `scripts/` connect them. So when the university data comes from
the FastAPI instead of files, only `adapters/` changes.

`adapters/scenario.py` in the college optimizer is where the input is put together: it reads
the files through the other adapters and passes the data to `core/`.

The project is described by one `pyproject.toml` at the top: its dependencies, and its five
packages (`massar_data`, `college_optimizer`, `student_optimizer`, `exam_optimizer`, `scripts`). Install it once with `.venv/bin/python -m pip install -e .`.
[`requirements.lock`](requirements.lock) pins the exact versions tested on Linux with CPython
3.14.8; install them first with `.venv/bin/python -m pip install -r requirements.lock` to get
the same environment.
