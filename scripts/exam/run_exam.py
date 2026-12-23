"""Plan the exams of one profile in massar_data/input/exams.json, from the published timetable.

    .venv/bin/python scripts/exam/run_exam.py --profile midterm
    .venv/bin/python scripts/exam/run_exam.py --profile final --seconds 120
    .venv/bin/python scripts/exam/run_exam.py --profile final --new      # ignore the saved schedule

It runs the files in this folder in order, and stops when one of them fails:

1. ``confirmed_courses.py``: the courses each student can really take;
2. ``exam_plan.py``: the exam schedule for those courses.

It does not build the college timetable: run scripts/college/run_college.py for that.
"""

import argparse
import subprocess
import sys
from pathlib import Path

from massar_data import load_exams

HERE = Path(__file__).resolve().parent
# confirmed_courses.py exits with this when some students cannot get their courses: a finding
# to read, not a failure that stops the exams.
SOME_STUDENTS_STOPPED = 3


def main(argv=None):
    parser = argparse.ArgumentParser(description='Plan the exams of one profile in exams.json.')
    parser.add_argument(
        '--profile', required=True, help='the profile in exams.json, such as midterm or final'
    )
    parser.add_argument('--seconds', type=float, help='how long the exam solver may search')
    parser.add_argument(
        '--new', action='store_true', help='plan from scratch instead of keeping the saved exam times'
    )
    args = parser.parse_args(argv)
    try:
        profiles = load_exams()
    except ValueError as error:  # InputError: exams.json does not follow the contract.
        print(error, file=sys.stderr)
        return 2
    if args.profile not in profiles:
        print(f'No profile {args.profile!r} in exams.json; profiles: {", ".join(profiles)}.', file=sys.stderr)
        return 2
    exams = ['exam_plan.py', '--profile', args.profile]
    if args.seconds is not None:
        exams += ['--seconds', str(args.seconds)]
    if args.new:
        exams.append('--new')
    for (file, *options), findings in ((['confirmed_courses.py'], SOME_STUDENTS_STOPPED), (exams, 0)):
        print(f'=== {file} ===', flush=True)
        code = subprocess.run([sys.executable, str(HERE / file), *options], check=False).returncode
        if code not in (0, findings):
            print(f'{file} stopped with exit code {code}.', file=sys.stderr)
            return code
    return 0


if __name__ == '__main__':
    sys.exit(main())
