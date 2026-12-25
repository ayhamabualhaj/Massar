"""Check the input folder, or regenerate its JSON Schemas.

.venv/bin/python -m massar_data.cli.main check [FOLDER]     # exit 0 when every file follows the contract
.venv/bin/python -m massar_data.cli.main schemas            # rewrite massar_data/schemas/*.schema.json
"""

import argparse
import json
import sys
from pathlib import Path

from massar_data.adapters.loader import InputError, check_student_file, load_exams, load_input, load_limits
from massar_data.models.contract import EXAMS_FILE, FILES, LIMITS_FILE, ExamsFile, LimitsFile


def check(folder) -> int:
    try:
        data = load_input(folder)
        exams = load_exams(folder)
        limits = load_limits(folder)
        student = check_student_file(folder)
    except InputError as error:
        print(error, file=sys.stderr)
        return 1
    print(f'{data.folder}: valid.')
    print(
        f'  {len(data.courses)} courses, {len(data.programs)} programs, {len(data.students)} students, '
        f'{len(data.teachers)} teachers, {len(data.rooms)} rooms; term {data.rules.current_year}/'
        f'{data.rules.current_semester}, demand from {data.rules.demand_source}'
    )
    print(f'  fingerprint {data.fingerprint}')
    for name, profile in exams.items():
        print(
            f'  exam profile {name}: {profile.start_date} to {profile.end_date}, {profile.duration_minutes} minutes'
        )
    for name, limit in limits:
        values = ', '.join(f'{key} {value}' for key, value in limit)
        print(f'  limits {name}: {values}')
    if student:
        print(f'  student.json: {student.program_id}, {len(student.previously_enrolled)} course attempts')
    return 0


def schemas() -> int:
    target = Path(__file__).resolve().parents[1] / 'schemas'
    target.mkdir(parents=True, exist_ok=True)
    for name, model in {**FILES, EXAMS_FILE: ExamsFile, LIMITS_FILE: LimitsFile}.items():
        schema = model.model_json_schema()
        schema['$schema'] = 'https://json-schema.org/draft/2020-12/schema'
        schema['$id'] = name.replace('.json', '.schema.json')
        path = target / schema['$id']
        path.write_text(json.dumps(schema, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(path)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog='python -m massar_data.cli.main', description=__doc__.splitlines()[0]
    )
    parser.add_argument('command', choices=('check', 'schemas'))
    parser.add_argument('folder', nargs='?', help='check only; default: massar_data/input/, or $MASSAR_INPUT')
    args = parser.parse_args(argv)
    return check(args.folder) if args.command == 'check' else schemas()


if __name__ == '__main__':
    sys.exit(main())
