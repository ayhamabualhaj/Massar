"""Run the student schedule planner.

From this folder:

    ../.venv/bin/python main.py --student 2004_AI_001              # a student in massar_data
    ../.venv/bin/python main.py --student 02_SE_year2              # an example from examples/
    ../.venv/bin/python main.py --student 02_SE_year2 --difficulty easy   # another pace, this run only
    ../.venv/bin/python main.py --request mine.json                # a student file from anywhere

By default it reads the timetable that college_optimizer/main.py last published in
massar_data/output/college/ and writes massar_data/output/student/schedule.csv. Same as: python -m student_optimizer
"""
from student_optimizer.cli.main import main

if __name__ == "__main__":
    raise SystemExit(main())
