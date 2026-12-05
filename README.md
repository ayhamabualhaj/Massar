# Massar

This repository holds two separate projects:

- **[college_optimizer/](college_optimizer/README.md)** is the faculty timetabler. It plans sections and assigns times, rooms and teachers for the IT college, then publishes a checked timetable.
- **[student_optimizer/](student_optimizer/PLAN.md)** is the student schedule planner (planned). Each student gets a few clash-free weekly schedules built from the published college timetable, ranked by the student's own preferences.

The student planner only reads the college optimizer's published output and settings. It never changes them.

Both projects use the virtual environment at `.venv/` in this folder. Each has a `main.py`. Run either one from this folder:

```bash
cd college_optimizer && ../.venv/bin/python main.py   # build and publish the college timetable
cd student_optimizer && ../.venv/bin/python main.py   # plan a student's week from it
```

In PyCharm, use the **College optimizer** and **Student planner** run configurations.
