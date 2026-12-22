"""Run the whole project: publish the college timetable, then plan one student and the exams if asked.

    .venv/bin/python main.py                          # the college side only
    .venv/bin/python main.py --student 2004_AI_004    # ... then plan that student
    .venv/bin/python main.py --exams midterm          # ... then plan that exam profile (exams.json)
    .venv/bin/python main.py --replace-edited         # replace a timetable this computer did not publish

``demand_source`` in massar_data/input/rules.json chooses where the course demand
comes from:

- ``forecast`` (the default): the college optimizer projects demand from the number of
  students in each major, then the student planner plans the student given with --student.
- ``students``: the course demand comes from the student records. The student side first
  chooses every student's courses, the college optimizer builds the timetable from them, and
  every student is then checked against the new timetable before the student is planned.

A step runs only when the one before it succeeded, so the student's schedule always comes
from the timetable that was just published. Each step can also be run alone.
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path

from massar_data import input_folder, load_exams, load_input, output_folder

ROOT = Path(__file__).resolve().parent
COLLEGE = ROOT / 'college_optimizer'
STUDENT = ROOT / 'student_optimizer'
EXAM = ROOT / 'exam_optimizer'
# The hand-off: the student side writes the demand here and the college reads it.
REQUESTS = output_folder('student') / 'course_requests.json'
PYTHON = sys.executable

# Right after the college publishes: the university timetable every student is planned from.
UNIVERSITY = ('University timetable', STUDENT, [PYTHON, '-m', 'student_optimizer.cli.university'])
CHECK = ('Timetable check for every student', STUDENT, [PYTHON, '-m', 'student_optimizer.cli.check'])
FORECAST = (('College optimizer', COLLEGE, [PYTHON, 'main.py']), UNIVERSITY)
STUDENTS = (
    (
        'Course demand from student records',
        STUDENT,
        [PYTHON, '-m', 'student_optimizer.cli.demand', '--output', str(REQUESTS)],
    ),
    ('College optimizer', COLLEGE, [PYTHON, 'main.py', '--requests', str(REQUESTS)]),
    UNIVERSITY,
    CHECK,
)
# The timetable check exits with 3 when some students cannot get their courses: a finding
# to read, not a failure that stops the run. Any other code (a crash is 1) stops it.
FINDINGS = {'Timetable check for every student': 3}


def check_options(data, student, exams):
    """Refuse a wrong --student or --exams now, not after the college solver has run for hours."""
    if student and student not in {s.student_id for s in data.students}:
        raise ValueError(f'--student: no student {student!r} in massar_data/input/students.json.')
    if exams:
        profiles = load_exams()
        if exams not in profiles:
            raise ValueError(f'--exams: no profile {exams!r} in exams.json; profiles: {", ".join(profiles)}.')


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Publish the college timetable, then plan one student and the exams.'
    )
    parser.add_argument(
        '--student', help='a student_id in massar_data/input/students.json to plan at the end'
    )
    parser.add_argument(
        '--exams',
        metavar='PROFILE',
        help='plan this exam profile at the end, such as midterm or final (massar_data/input/exams.json)',
    )
    parser.add_argument(
        '--replace-edited',
        action='store_true',
        help='let the college replace a timetable that was edited or not published on this computer',
    )
    args = parser.parse_args(argv)
    if os.environ.get('MASSAR_INPUT'):
        # Each step runs in its own folder, where a relative path would point elsewhere.
        os.environ['MASSAR_INPUT'] = str(input_folder())
    try:
        data = load_input()
        source = data.rules.demand_source
        check_options(data, args.student, args.exams)
    except ValueError as error:  # InputError: the input does not follow the contract.
        print(error, file=sys.stderr)
        return 2
    print(f'Demand source: {source}', flush=True)
    steps = STUDENTS if source == 'students' else FORECAST
    if args.replace_edited:
        steps = tuple(
            (name, folder, [*command, '--replace-edited'] if folder == COLLEGE else command)
            for name, folder, command in steps
        )
    if args.student:
        steps = (*steps, ('Student planner', STUDENT, [PYTHON, 'main.py', '--student', args.student]))
    if args.exams:
        # The exams need every student's courses, which the timetable check works out.
        if CHECK not in steps:
            steps = (*steps, CHECK)
        steps = (*steps, ('Exam planner', EXAM, [PYTHON, 'main.py', '--profile', args.exams]))
    for name, folder, command in steps:
        print(f'=== {name} ===', flush=True)
        code = subprocess.run(command, cwd=folder, check=False).returncode
        if code and code != FINDINGS.get(name):
            print(f'{name} stopped with exit code {code}.', file=sys.stderr)
            return code
    return 0


if __name__ == '__main__':
    sys.exit(main())
