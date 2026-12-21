# Exam planner

Plans the **midterm** and **final** exams of the IT college, each in its own run.

```bash
.venv/bin/python -m exam_optimizer.cli.main --type midterm
.venv/bin/python -m exam_optimizer.cli.main --type final --seconds 120
.venv/bin/python main.py --exams final        # from the top folder: after the college timetable
```

## What it reads

| From | What for |
|---|---|
| `massar_data/input/exams.json` | the period: dates, days off, exam length, times of day |
| `massar_data/input/courses.json`, `rooms.json` | course names and kinds, the rooms and their seats |
| `massar_data/output/college/timetable.csv` | the courses that run this term: each gets one exam |
| `massar_data/output/student/timetable_check.csv` | each student's courses: who sits which exam |

Run the timetable check first (`python -m student_optimizer.cli.check`). The root `main.py`
does this for you when you pass `--exams`. Field training and graduation projects have no exam.
All sections of a course sit the same exam together.

## The days

- An exam is **1 hour** for midterms and **1 hour 30 minutes** for finals (`duration_minutes`).
- Exams run **Sunday to Thursday** inside the period given by `start_date` and `end_date`.
- `weekdays_off` turns off a weekday for the whole period (1 = Sunday ... 7 = Saturday).
  **Friday (6) and Saturday (7) are off because exams.json lists them there**, like any other
  weekday off. Take one out and it becomes an exam day.
- `dates_off` turns off single days, each with a reason (a holiday on an unusual day, an event).
- Exams start at `day_start` and, one exam plus `break_minutes` apart, while they finish by
  `day_end`. With the defaults (09:00 to 17:00, a 30-minute break), midterms start at 09:00, 10:30,
  12:00, 13:30 and 15:00, and finals at 09:00, 11:00, 13:00 and 15:00.

## The rules

Always kept:
- every exam gets one time;
- no student has two exams at the same time;
- no student has more than `max_exams_per_day` exams in a day (default 2);
- the students at one time fit in the rooms.

As far as possible: few students sit two exams on the same day.

When no schedule can keep every rule, nothing is written and the message says what to loosen
(a longer period, fewer weekdays or dates off, a higher `max_exams_per_day`).

## What it writes

In `massar_data/output/exam/`:
- `<type>_schedule.csv`: every exam with its date, day, time and rooms (a large exam is split over several rooms);
- `<type>_students.csv`: every student's exams in time order.

## Code

| Folder | What is in it |
|---|---|
| `core/calendar.py` | which days have exams and the times an exam can start |
| `core/students.py` | who sits which exam, counted for the solver |
| `core/solver.py` | the CP-SAT model |
| `core/rooms.py` | seats each exam in rooms once its time is known |
| `core/checker.py` | checks the finished schedule against every rule |
| `adapters/` | reads massar_data, writes the CSV files |
| `cli/main.py` | the command |

Tests: `cd exam_optimizer && ../.venv/bin/python -m unittest discover -s tests`
