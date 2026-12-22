"""Command-line options and the prepare, solve, export workflow."""

import argparse
import hashlib
import json
import math
import os
import platform
import subprocess
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import ortools

from college_optimizer.adapters import inputs
from college_optimizer.adapters.runs import (
    DEFAULT_OUTPUT,
    PublishError,
    check_replaceable,
    new_run_dir,
    previous_solution,
    prune_runs,
    publish_run,
    recover_interrupted_publish,
    run_store,
    state_lock,
    verify_run,
    write_outputs,
)
from college_optimizer.adapters.scenario import prepare_scenario
from college_optimizer.core.shared.budget import remaining, run_budget
from college_optimizer.core.shared.errors import need
from college_optimizer.core.shared.fill import fill_line, section_fill
from college_optimizer.core.shared.not_offered import not_offered_rows
from college_optimizer.core.shared.scheduling.checker import check_saved_timetable
from college_optimizer.core.shared.scheduling.solver import solve
from college_optimizer.core.shared.scheduling.supervision import assign_project_supervision
from massar_data import input_folder, output_folder

DEFAULT_SECONDS = 900
MAX_SECONDS = 24 * 3600
EXIT_OK = 0
EXIT_NO_TIMETABLE = 2


CODE_FOLDERS = ('core', 'models', 'adapters', 'cli')


def _code_files(root: Path) -> list[Path]:
    """The optimizer's own Python files (not its tests, data or history)."""
    files = [root / '__init__.py', *(p for folder in CODE_FOLDERS for p in (root / folder).rglob('*.py'))]
    return [p for p in files if p.is_file()]


def main(argv: list[str] | None = None) -> int:
    """Read the run options, prepare course demand, find a timetable, and save the result.

    Every run is recorded in the companion extra information folder. Only a run with an
    independently validated timetable replaces the active output. Returns the process
    exit status: 0 when a validated timetable was published, 2 otherwise.
    """
    root = Path(__file__).resolve().parents[1]
    parser = _argument_parser()
    # args holds the options for this run, including defaults for any you left out.
    args = parser.parse_args(argv)
    if args.seconds is not None and not 0 < args.seconds <= MAX_SECONDS:
        parser.error(f'--seconds must be greater than zero and at most {MAX_SECONDS:g} seconds (24 hours).')
    if args.deterministic_work is not None and (
        not math.isfinite(args.deterministic_work)
        or args.deterministic_work <= 0
        or args.workers not in (None, 1)
        or args.total_seconds is not None
    ):
        parser.error(
            '--deterministic-work needs a positive finite limit, one worker and no wall-clock deadline.'
        )
    if args.seed_run and (args.reuse_exact or args.fixed_sections or args.deterministic_work):
        parser.error('--seed-run is for warm-started section planning.')
    if args.total_seconds is not None and not 0 < args.total_seconds <= MAX_SECONDS:
        parser.error('--total-seconds must be positive and at most 86400.')
    if args.requests and args.fixed_sections:
        parser.error('--requests creates course demand; use section planning rather than --fixed-sections.')
    out = (args.output or DEFAULT_OUTPUT).resolve()
    state = run_store(root, out)
    old_mask = os.umask(0o077)
    try:
        with state_lock(state, '.workflow.lock'):
            run_dir = new_run_dir(state)
            try:
                rules = inputs.rules()
                if rules['demand_source'] == 'students' and not (args.requests or args.input):
                    need(
                        not args.fixed_sections,
                        'massar_data/input/rules.json: demand_source is students, which plans sections from the '
                        'student records; --fixed-sections keeps the sections as they are.',
                    )
                    args.requests = _requests_from_students(root)
                if args.seconds is None:
                    args.seconds = (
                        DEFAULT_SECONDS if args.deterministic_work else rules['time_limit_minutes'] * 60
                    )
                if args.total_seconds is not None:
                    args.seconds = min(args.seconds, args.total_seconds)
                deadline = None if args.deterministic_work else args.seconds
                with run_budget(deadline, args.deterministic_work):
                    return _run(root, args, out, state, run_dir)
            except (ValueError, KeyError, TypeError, OSError, PublishError) as error:
                message = f'{type(error).__name__}: {error}'
                (run_dir / 'error.json').write_text(json.dumps({'error': message}, ensure_ascii=False))
                print(f'Run failed: {message}. Details: {run_dir}', file=sys.stderr)
                prune_runs(state)
                return EXIT_NO_TIMETABLE
    except OSError as error:
        print(f'Cannot access run storage: {error}', file=sys.stderr)
        return EXIT_NO_TIMETABLE
    finally:
        os.umask(old_mask)


def _requests_from_students(root):
    """Build the course requests from the student records, as the root main.py does first.

    Runs the student side's demand step (student_optimizer/cli/demand.py) and
    returns the course requests file it wrote: massar_data/output/student/course_requests.json.
    """
    student = root.parent / 'student_optimizer'
    requests = output_folder('student') / 'course_requests.json'
    need(
        (student / 'cli' / 'demand.py').is_file(),
        f'massar_data/input/rules.json: demand_source is students, but the student records program was not '
        f'found at {student}. Pass --requests, or set demand_source to forecast.',
    )
    print('demand_source is students: building the course demand from the student records.', flush=True)
    code = subprocess.run(
        [sys.executable, '-m', 'student_optimizer.cli.demand', '--output', str(requests)],
        cwd=student,
        # It runs in another folder, where a relative $MASSAR_INPUT would point elsewhere.
        env={**os.environ, 'MASSAR_INPUT': str(input_folder())},
        check=False,
    ).returncode
    need(code == 0, f'building the course demand from the student records stopped with exit code {code}.')
    return requests


def _run(root, args, out, state, run_dir):
    """One run inside the run folder ``run_dir``: prepare, solve, save, then publish.

    Prepares the input (``prepare_scenario``), picks the timetable to start from, solves
    (or replays a saved timetable with ``--reuse-exact``), prints the summary lines, writes
    the run's files and publishes it as the active timetable when it passed every check.
    Returns 0 when it was published, 2 otherwise.
    """
    started = time.monotonic()
    reports = state / 'reports'
    recover_interrupted_publish(state, reports, out / 'timetable.csv')
    check_replaceable(state, out / 'timetable.csv', args.replace_edited)
    scenario = prepare_scenario(args.input, args.requests, fixed_sections=args.fixed_sections)
    data = scenario.data
    data['solver_memory_limit_mb'] = args.memory_mb
    data['solver_workers'] = args.workers or data.get('solver_workers', 4)
    data['solver_route_limit'] = args.routes or data.get('solver_route_limit', 3)
    if args.deterministic_work is not None:
        data.update(solver_workers=1, deterministic_work=args.deterministic_work)
    budget = (
        f'{args.deterministic_work:g} deterministic work units per phase'
        if args.deterministic_work
        else f'{args.seconds:g} seconds'
    )
    print(
        f'Solver budget: {budget}; {data["solver_workers"]} search workers; memory guard {args.memory_mb} MB.',
        flush=True,
    )
    # A fingerprint lets us recognize the exact input used for an earlier timetable.
    input_sha256 = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    if args.reuse_exact:
        marker = state / 'PUBLISHED_RUN.txt'
        if marker.is_file():
            run_name = marker.read_text().strip()
            need(
                Path(run_name).name == run_name and run_name not in ('', '.', '..'),
                'Invalid active run name.',
            )
            verify_run(state / 'runs' / run_name)
    if args.seed_run:
        # A run you name replaces the search for the latest one (--seed-run excludes --fixed-sections).
        verify_run(args.seed_run)
        hint = json.loads((args.seed_run / 'result.json').read_text())
    else:
        hint = previous_solution(state, input_sha256, exact=args.fixed_sections or args.reuse_exact)
    if args.deterministic_work and not args.reuse_exact:
        hint = None
    if hint is not None and (('planned_sections' in hint) == args.fixed_sections):
        hint = None
    preparation_seconds = time.monotonic() - started
    if args.reuse_exact and hint is not None:
        validation = check_saved_timetable(data, hint)
        result = dict(
            hint, validation=validation, reused_run=hint.get('run_metadata', {}).get('generated_at')
        )
    else:
        result = solve(
            data,
            optimize=not args.no_optimize,
            seconds=remaining(args.seconds),
            plan_sections=not args.fixed_sections,
            hints=hint,
        )
        assign_project_supervision(data, result)
    result['day_numbering'] = data['day_numbering']
    result['run_metadata'] = dict(
        generated_at=datetime.now(UTC).isoformat(),
        python_version=platform.python_version(),
        ortools_version=ortools.__version__,
        time_budget_seconds=None if args.deterministic_work else args.seconds,
        input_sha256=input_sha256,
        # The massar_data/input/ files this run read: the university data behind the timetable.
        input_folder_sha256=inputs.fingerprint() if args.input is None else None,
        preparation_seconds=preparation_seconds,
        code_sha256=hashlib.sha256(b''.join(p.read_bytes() for p in sorted(_code_files(root)))).hexdigest(),
        demand_source=scenario.demand_source,
        constraints=dict(rooms=True, student_groups=True, teachers=data['teachers_enabled']),
    )
    print(result['status'], result['diagnostics'])
    seeded = result.get('search_statistics', {}).get('incumbent_hint_applied')
    if hint is not None and seeded is not None:
        print(
            'The search started from the previous timetable.'
            if seeded
            else 'The previous timetable did not fit this input; the search started from scratch.',
            flush=True,
        )
    if result.get('section_plan'):
        plan = result['section_plan']
        print(f'Opened sections: {plan["opened_sections"]}; minimum proven: {plan["minimum_proven"]}')
    if result['validation']:
        print(f'Validation: {result["validation"]["hard_rule_violations"]} hard constraint violations.')
    result['section_fill'] = section_fill(data, result)
    if result['section_fill']:
        print(fill_line(result['section_fill']), flush=True)
    if data.get('closed_courses'):
        result['closed_courses'] = data['closed_courses']
    if args.input is None and result['has_solution']:
        result['courses_not_offered'] = not_offered_rows(inputs.college_courses(), data, result)
        reasons = Counter(row['السبب'] for row in result['courses_not_offered'])
        print(
            'Courses not offered: ' + '; '.join(f'{n} {reason}' for reason, n in reasons.items()), flush=True
        )
    write_outputs(scenario, result, run_dir)
    print(f'Run saved in {run_dir}', flush=True)
    if not result.get('publishable'):
        print(
            f'NOT PUBLISHED: no approved timetable ({result["status"]}). '
            f'The active timetable in {out} was left unchanged.',
            flush=True,
        )
        prune_runs(state)
        return EXIT_NO_TIMETABLE
    try:
        publish_run(
            run_dir, state, reports, timetable=out / 'timetable.csv', replace_edited=args.replace_edited
        )
    except PublishError as error:
        print(f'NOT PUBLISHED: {error} The active timetable in {out} was left unchanged.', flush=True)
        return EXIT_NO_TIMETABLE
    prune_runs(state)
    print(f'Published timetable: {out / "timetable.csv"}', flush=True)
    return EXIT_OK


def _argument_parser():
    """Define the options you can pass when starting Massar and their default values."""
    parser = argparse.ArgumentParser(description='Estimate course demand and plan a timetable.')
    parser.add_argument(
        '--input',
        type=Path,
        help="A section list to schedule as is, such as a run's input_snapshot.json (default: build the demand with the forecast).",
    )
    parser.add_argument('--requests', type=Path, help='JSON list of explicit student course-request bundles.')
    parser.add_argument(
        '--output',
        type=Path,
        help='Directory for timetable.csv. Run details go in the adjacent extra information folder.',
    )
    parser.add_argument(
        '--seconds',
        type=float,
        help='Override time_limit_minutes in massar_data/input/rules.json for this run, in seconds (maximum: 24 hours).',
    )
    parser.add_argument(
        '--workers',
        type=int,
        choices=[1, 2, 4, 8],
        help='Parallel section-search workers (default: input setting, otherwise 4).',
    )
    parser.add_argument(
        '--routes',
        type=int,
        choices=range(1, 9),
        help='Maximum timetable routes per estimated group in compact search (default: input setting, otherwise 3).',
    )
    parser.add_argument(
        '--memory-mb',
        type=int,
        default=16384,
        help='Observed solver process memory budget (default: 16384 MB = 16 GB); sampled stop guard.',
    )
    parser.add_argument('--seed-run', type=Path, help='Seed a section search from an archived validated run.')
    parser.add_argument(
        '--replace-edited', action='store_true', help='Replace an edited or pre-existing timetable.'
    )
    parser.add_argument(
        '--deterministic-work',
        type=float,
        help='Single-worker deterministic CP-SAT work units per search phase, including forecast generation.',
    )
    parser.add_argument(
        '--reuse-exact', action='store_true', help='Replay an identical saved input after validation.'
    )
    parser.add_argument(
        '--total-seconds', type=float, help='Overall preparation and search budget in seconds.'
    )
    parser.add_argument(
        '--fixed-sections',
        action='store_true',
        help='Keep the supplied section list; do not minimize its count.',
    )
    parser.add_argument('--no-optimize', action='store_true', help='Skip second-stage timetable preferences.')
    return parser


if __name__ == '__main__':
    sys.exit(main())
