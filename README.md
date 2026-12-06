# Massar

This repository holds two separate projects:

- **[college_optimizer/](college_optimizer/README.md)** is the faculty timetabler. It plans sections and assigns times, rooms and teachers for the IT college, then publishes a checked timetable.
- **[student_optimizer/](student_optimizer/PLAN.md)** is the student schedule planner (planned). Each student gets a few clash-free weekly schedules built from the published college timetable, ranked by the student's own preferences.

The student planner only reads the college optimizer's published output and settings. It never changes them.

Both projects use the virtual environment at `.venv/` in this folder. Each has a `main.py`. Run either one from this folder:

```bash
.venv/bin/python main.py                              # both: publish the timetable, then plan the student
cd college_optimizer && ../.venv/bin/python main.py   # only build and publish the college timetable
cd student_optimizer && ../.venv/bin/python main.py   # only plan a student's week from it
```

The root `main.py` runs the college optimizer and, when it succeeds, the student planner for
the student chosen in `student_optimizer/settings.json`. With `demand_source,students` in
`college_optimizer/settings/rules.csv`, it first chooses every student's courses from the
student records, builds the timetable from them, and checks every student against it. The college solver can take up to
the time limit in `college_optimizer/settings/rules.csv`. To try another student without
re-solving the college timetable, run the student planner alone.

In PyCharm, use the **Massar (college + student)** run configuration for both, or
**College optimizer** and **Student planner** for one step.
