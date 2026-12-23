# Exam planner

Plans the exams of the IT college for one **profile** in `massar_data/input/exams.json`:
`midterm` or `final` (or any other profile you add). Each profile holds all its own settings.

```bash
.venv/bin/python -m exam_optimizer.cli.main --profile midterm
.venv/bin/python -m exam_optimizer.cli.main --profile final --seconds 120
.venv/bin/python -m exam_optimizer.cli.main --profile final --new   # ignore the saved schedule
.venv/bin/python pipeline/main.py --exams midterm   # from the top folder: after the college timetable
```

## What it reads

| From | What for |
|---|---|
| `massar_data/input/exams.json` | the profiles: dates, days off, exam length, start times, computer exams, lecture rooms |
| `massar_data/input/courses.json`, `rooms.json` | course names and kinds; the rooms, their seats and their type (`computer_lab` or classroom) |
| `massar_data/output/college/timetable.csv` | the courses that run this term (each gets one exam) and, for midterms, the rooms their lectures take |
| `massar_data/output/student/confirmed_courses.csv` | each student's courses: who sits which exam |

Run the confirmed courses step first (`python -m student_optimizer.cli.confirmed_courses`). The pipeline
does this for you when you pass `--exams`. The planner stops when the timetable, the student data or
the student planner's code changed after it ran, so no student is planned from an old list. Field training and graduation projects have no exam.
All sections of a course sit the same exam together.

## A profile

```json
"midterm": {
  "start_date": "2026-11-15", "end_date": "2026-11-26",
  "duration_minutes": 60, "day_start": "09:00", "day_end": "17:00", "break_minutes": 0,
  "weekdays_off": [6, 7], "dates_off": [{"date": "2026-11-18", "reason": "يوم وطني"}],
  "max_exams_per_day": 2,
  "rooms_busy_with_lectures": true,
  "computer_exams": ["0612112", "0612347"]
}
```

- **Days:** every day from `start_date` to `end_date`, except the weekdays in `weekdays_off`
  (1 = Sunday ... 7 = Saturday; Friday and Saturday are off because they are listed) and the
  single days in `dates_off`, each with its reason.
- **Times:** `start_times` (for example `["08:30", "10:00", "11:30"]`, the lecture blocks), at
  least one exam length apart, when given; otherwise from `day_start`, one exam plus `break_minutes` apart, while the exam ends by
  `day_end`. 60-minute exams with no break run every hour from 09:00 to 16:00.
- **Computer or paper:** the courses in `computer_exams` sit their exam on computers, in a lab
  (`rooms.json` type `computer_lab`). Every other exam is on paper, in a classroom. This does
  not depend on where the course is taught.
- **Lectures (midterms):** with `rooms_busy_with_lectures`, a room that has a lecture at that time
  on that weekday in the college timetable is not used. Students' own lectures do not matter:
  a student may miss a lecture to sit an exam. Finals leave it `false`: every room is free.

## The rules

Always kept:
- every exam gets one time;
- no student has two exams at the same time;
- no student has more than `max_exams_per_day` exams in a day;
- at each time, the computer exams fit in the free labs and the paper exams in the free classrooms.

Several exams may run at the same time in different rooms, and several exams may share one
room (mixing) while it has seats. A large exam is split over several rooms.

As far as possible, in this order:
- an exam already in the saved `exam_schedule.csv` keeps its time, so announced dates stay the same (the run
  lists any that had to move; `--new` plans from scratch);
- few students sit two exams on the same day.

When no schedule can keep every rule, nothing is written and the message says what to loosen.

## What it writes

One folder per profile, `massar_data/output/exam/midterm/` and `massar_data/output/exam/final/`, each with:
- `exam_schedule.csv`: every exam with its type (computer or paper), date, time and rooms;
- `rooms.csv`: every room in use at every time, with the exams sharing it (for the invigilators);
- `students.csv`: every student's exams in time order.

## Code

| Folder | What is in it |
|---|---|
| `core/calendar.py` | which days have exams and the times an exam can start |
| `core/availability.py` | which rooms each exam time can use (lectures take rooms during midterms) |
| `core/students.py` | who sits which exam, counted for the solver |
| `core/solver.py` | the CP-SAT model |
| `core/rooms.py` | seats each exam in free rooms of its kind once its time is known |
| `core/checker.py` | checks the finished schedule against every rule |
| `adapters/` | reads massar_data, writes the CSV files |
| `cli/main.py` | the command |

Tests: `cd exam_optimizer && ../.venv/bin/python -m unittest discover -s tests`
