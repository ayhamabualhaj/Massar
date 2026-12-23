"""Build the college timetable from the current data.

    .venv/bin/python scripts/college/run_college.py
    .venv/bin/python scripts/college/run_college.py --replace-edited   # replace a timetable this computer did not publish

It runs the files in this folder in order, and stops when one of them fails:

1. ``demand.py``: every student's courses, from the student records;
2. ``college_timetable.py``: the college timetable, built for those courses;
3. ``university_timetable.py``: the college timetable plus the other faculties' sections.

With ``demand_source`` ``forecast`` in massar_data/input/rules.json, the college projects the
demand from the number of students in each major, so step 1 is skipped.

The steps never call each other: each reads and writes massar_data. Each can also be run alone.
"""

import argparse
import subprocess
import sys
from pathlib import Path

from massar_data import load_input

HERE = Path(__file__).resolve().parent


def main(argv=None):
    parser = argparse.ArgumentParser(description='Build the college timetable from the current data.')
    parser.add_argument(
        '--replace-edited',
        action='store_true',
        help='replace a timetable that was edited or not published on this computer',
    )
    args = parser.parse_args(argv)
    try:
        source = load_input().rules.demand_source
    except ValueError as error:  # InputError: the input does not follow the contract.
        print(error, file=sys.stderr)
        return 2
    print(f'Demand source: {source}', flush=True)
    college = ['college_timetable.py', *(['--replace-edited'] if args.replace_edited else [])]
    steps = [college, ['university_timetable.py']]
    if source == 'students':
        steps.insert(0, ['demand.py'])
    for file, *options in steps:
        print(f'=== {file} ===', flush=True)
        code = subprocess.run([sys.executable, str(HERE / file), *options], check=False).returncode
        if code:
            print(f'{file} stopped with exit code {code}.', file=sys.stderr)
            return code
    return 0


if __name__ == '__main__':
    sys.exit(main())
