"""Run the student schedule planner.

From this folder:

    ../.venv/bin/python main.py                       # request.json, or the example request
    ../.venv/bin/python main.py --request mine.json   # a specific request
    ../.venv/bin/python main.py --run PATH            # a specific published timetable

By default it reads the timetable that college_optimizer/main.py last published and
writes options.json in the current folder. Same as: python -m student_planner
"""
from student_planner.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
