"""Copy the published run behind the committed timetable into the repository's reference folder.

Runs are stored privately (~/.local/state/massar/...), so a fresh clone has none. Tests in a
fresh clone fall back to ``extra information/college_output/``, which must therefore be the
same run as ``massar_data/output/college/timetable.csv``. Run this after
publishing a timetable you intend to commit:

    .venv/bin/python scripts/college/refresh_reference.py
"""

import shutil
import sys
from pathlib import Path

from college_optimizer.adapters.runs import DEFAULT_OUTPUT, run_store, verify_run

ROOT = Path(__file__).resolve().parents[2] / 'college_optimizer'

REFERENCE = ROOT / 'extra information' / 'college_output'
TIMETABLE = DEFAULT_OUTPUT / 'timetable.csv'
COPIED_FILES = ('result.json', 'input_snapshot.json', 'timetable.csv')
COPIED_FOLDERS = ('by_major', 'by_teacher')


def main() -> int:
    store = run_store(ROOT, DEFAULT_OUTPUT)
    marker = store / 'PUBLISHED_RUN.txt'
    if not marker.is_file():
        print(f'No published run in {store}. Run scripts/college/run_college.py first.', file=sys.stderr)
        return 1
    name = marker.read_text(encoding='utf-8').strip()
    run = store / 'runs' / name
    verify_run(run)
    if (run / 'timetable.csv').read_bytes() != TIMETABLE.read_bytes():
        print(
            f'Run {name} did not produce the current {TIMETABLE.relative_to(ROOT.parent)}; nothing copied.',
            file=sys.stderr,
        )
        return 1
    for file in COPIED_FILES:
        shutil.copyfile(run / file, REFERENCE / file)
    for folder in COPIED_FOLDERS:
        shutil.rmtree(REFERENCE / folder, ignore_errors=True)
        shutil.copytree(run / folder, REFERENCE / folder)
    (REFERENCE / 'PUBLISHED_RUN.txt').write_text(name + '\n', encoding='utf-8')
    print(f'Reference folder now holds run {name}.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
