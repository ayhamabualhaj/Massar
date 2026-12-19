"""Run the student schedule planner.

From this folder:

    ../.venv/bin/python main.py                       # plan from the profile and settings.json
    ../.venv/bin/python main.py --difficulty easy     # override the weekly pace for one run
    ../.venv/bin/python main.py --request mine.json   # a specific request
    ../.venv/bin/python main.py --run PATH            # a specific published timetable

By default it reads the timetable that college_optimizer/main.py last published and
writes output/student schedule/schedule.csv beside this script. Same as: python -m student_optimizer
"""
from student_optimizer.cli.main import main

if __name__ == "__main__":
    raise SystemExit(main())
