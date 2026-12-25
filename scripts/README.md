# Scripts

Every file you **run** is here, in one folder per job. The code that does the thinking stays in
`college_optimizer`, `student_optimizer` and `exam_optimizer`. Run the scripts from the top folder:

| Job | Command |
|---|---|
| Build the college timetable | `.venv/bin/python scripts/college/run_college.py` |
| Plan one student's week | `.venv/bin/python scripts/student/run_student.py` |
| Plan the exams | `.venv/bin/python scripts/exam/run_exam.py --profile midterm` |

`run_college.py` and `run_exam.py` start the other files in their folder, in order, and stop when one
fails. Each of those files can also be run alone.

| File | What it does | What it writes in `massar_data/output/` |
|---|---|---|
| `college/demand.py` | chooses every student's courses (only when `demand_source` is `students`) | `student/course_requests.json` |
| `college/college_timetable.py` | builds the college timetable for those courses | `college/timetable.csv` |
| `college/university_timetable.py` | adds the other faculties' sections | `university_timetable.csv` |
| `student/run_student.py` | plans the week of the student in `massar_data/input/student.json` | `student/student_schedule.csv` |
| `exam/confirmed_courses.py` | finds the courses each student can really take | `student/confirmed_courses.csv` |
| `exam/exam_plan.py` | plans the exams for those courses | `exam/<profile>/` |

`college/refresh_reference.py` is for developers: it copies the published run into the college's
reference folder, which its tests read.

**When to run what:** run the college again when the students, study plans or courses change; it can
take up to the college `time_limit_minutes` in `massar_data/input/limits.json`. The student and exam jobs use the
last published timetable, so they never wait for it.

A script only reads the options, connects reading (`adapters/`) to thinking (`core/`), and saves.
The scripts never call each other directly: each reads its files from `massar_data` and writes its result there.
