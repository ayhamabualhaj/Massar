"""Write the artifacts for one timetable run and publish validated runs."""

import csv
import hashlib
import io
import json
import os
import shutil
import tempfile
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None


from college_optimizer.adapters.forecast_groups import write_group_reports
from college_optimizer.adapters.forecast_reports import write_enrollment_reports
from college_optimizer.adapters.reports.audit import write_audit_reports
from college_optimizer.adapters.reports.timetable import (
    TABLE_COLUMNS,
    major_views,
    table_rows,
    teacher_views,
    timetable_json,
)
from college_optimizer.core.shared.errors import need
from college_optimizer.core.shared.not_offered import COLUMNS as NOT_OFFERED_COLUMNS
from college_optimizer.core.shared.scheduling.checker import check_saved_timetable
from college_optimizer.core.shared.sections import with_result_supervision
from college_optimizer.models.constants import INTAKE_FORECAST, SECTION_COUNTS
from college_optimizer.models.records import Result
from massar_data import output_folder

DEFAULT_OUTPUT = output_folder('college')
"""Where the college publishes its timetable by default: ``massar_data/output/college/``."""

# The courses the college schedules (massar_data/input/courses.json) that the timetable does not offer, and why.
NOT_OFFERED = 'courses_not_offered.csv'
# The timetable and the courses not offered in one file, with IDs in place of names, for the backend.
TIMETABLE_JSON = 'timetable.json'


@contextmanager
def state_lock(directory, name='.publish.lock'):
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (directory / name).open('a+b') as lock:
        if fcntl is not None:
            fcntl.flock(lock, fcntl.LOCK_EX)
        else:
            import msvcrt

            if lock.tell() == 0:
                lock.write(b'0')
                lock.flush()
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        yield


RUN_HISTORY = 20


def is_publishable(result: Result) -> bool:
    """A run may replace the active timetable only when it was independently validated."""
    validation = result.get('validation') or {}
    return bool(result.get('has_solution')) and validation.get('valid') is True


def new_run_dir(base: Path) -> Path:
    """Create a fresh, uniquely named folder for one run under ``base/runs``."""
    runs = Path(base) / 'runs'
    runs.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')
    return Path(tempfile.mkdtemp(prefix=stamp + '_', dir=runs))


def _filename(label):
    # Preserve department names in Arabic while encoding reserved filename characters.
    return ''.join(quote(c, safe='') if c in '%/\\:*?"<>|' or ord(c) < 32 else c for c in label)


def _write_csv(rows, path, columns=TABLE_COLUMNS):
    with path.open('w', newline='', encoding='utf-8-sig') as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)


def write_outputs(scenario, result: Result, run_dir: Path) -> Result:
    """Save the input, timetable, per-major views, result, and reports into one run folder.

    Nothing outside ``run_dir`` is touched; use :func:`publish_run` to promote it.
    """
    data = scenario.data
    run_dir = Path(run_dir)
    information = run_dir / 'reports'
    demand_run = scenario.demand_source != SECTION_COUNTS
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / 'input_snapshot.json').write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8'
    )
    # This run's graduation project supervisors live in the result, not the saved input.
    data = with_result_supervision(data, result)
    result['data_quality'] = write_audit_reports(
        data, scenario.reference, result, information / 'model_audit'
    )
    for issue in result['data_quality']['issues']:
        print(f'Data: {issue["code"]} = {issue["count"]}. {issue["message"]}')
    rows = table_rows(data, result, include_ids=True) if result['has_solution'] or demand_run else []
    if demand_run:
        result['timetable_export'] = {
            'kind': 'scheduled' if result['has_solution'] else 'unscheduled_capacity_proposals',
            'row_count': len(rows),
            'room_free_activity_rows': sum(
                bool(section.get('room_free_activity')) for section in data['sections']
            ),
            'has_assigned_times_and_rooms': bool(result['has_solution']),
            'has_group_section_assignments': bool(result['has_solution']),
        }
    result['publishable'] = is_publishable(result)
    (run_dir / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    _write_csv(rows, run_dir / 'timetable.csv', TABLE_COLUMNS)
    if result.get('courses_not_offered') is not None:
        _write_csv(result['courses_not_offered'], run_dir / NOT_OFFERED, NOT_OFFERED_COLUMNS)
    if result['has_solution']:
        exported = timetable_json(rows, result.get('courses_not_offered') or [])
        (run_dir / TIMETABLE_JSON).write_text(
            json.dumps(exported, ensure_ascii=False, indent=1) + '\n', encoding='utf-8'
        )
    by_major = run_dir / 'by_major'
    by_major.mkdir(exist_ok=True)
    for program, program_rows in major_views(data, rows).items():
        _write_csv(program_rows, by_major / f'{_filename(program)}.csv', TABLE_COLUMNS)
    if data.get('teachers_enabled') and result['has_solution']:
        by_teacher = run_dir / 'by_teacher'
        by_teacher.mkdir(exist_ok=True)
        for name, teacher_rows in teacher_views(data, rows, result).items():
            _write_csv(teacher_rows, by_teacher / f'{_filename(name)}.csv', TABLE_COLUMNS)
    if not result['has_solution'] and not demand_run:
        print('No feasible timetable. timetable.csv contains headers only; see result.json for diagnostics.')
    if scenario.demand_source == INTAKE_FORECAST:  # Forecast mode only (adapters/forecast_*.py).
        write_group_reports(data, result, information / 'student_groups', allow_unscheduled=True)
        write_enrollment_reports(data, result, scenario.curriculum, information / 'student_numbers')
    if demand_run:
        print(f'Capacity-only section lower bound: {result.get("required_sections_lower_bound")}')
        if data.get('room_free_course_codes'):
            print(
                f'Room-free project/training courses retained: {len(data["room_free_course_codes"])}; '
                'no fixed room/time reservations.'
            )
        if not result['has_solution']:
            if result['status'] == 'UNKNOWN':
                print(
                    'Search stopped before finding a schedule: feasibility is still unknown. '
                    'The run folder contains unscheduled capacity proposals only.'
                )
            elif result['status'] == 'INFEASIBLE':
                print('This scenario is proven infeasible under the configured constraints; see result.json.')
            else:
                print('No validated timetable was produced; see result.json for diagnostics.')
    hashes = {
        str(path.relative_to(run_dir)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in run_dir.rglob('*')
        if path.is_file()
    }
    (run_dir / 'checksums.json').write_text(json.dumps(hashes, indent=2), encoding='utf-8')
    return result


JOURNAL = '.publish_journal.json'
MANIFEST = '.published_files.json'
STAGED = '.publish-staged'
PREVIOUS = '.publish-previous'


class PublishError(RuntimeError):
    """A run could not be published; the active timetable was left unchanged."""


def _fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def verify_run(run_dir: Path):
    """Check that a run is complete and self-consistent before anything active is touched."""
    checksums = run_dir / 'checksums.json'
    if checksums.exists():
        expected = json.loads(checksums.read_text())
        actual = {
            str(p.relative_to(run_dir)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in run_dir.rglob('*')
            if p.is_file() and p != checksums
        }
        if expected != actual:
            raise PublishError('Run files have changed since export.')
    result_path = run_dir / 'result.json'
    if not result_path.is_file():
        raise PublishError(f'{run_dir}: result.json is missing.')
    result = json.loads(result_path.read_text(encoding='utf-8'))
    if not is_publishable(result):
        raise PublishError(f'{run_dir} has no validated timetable and cannot be published.')
    for name in ('timetable.csv', 'input_snapshot.json'):
        if not (run_dir / name).is_file():
            raise PublishError(f'{run_dir}: {name} is missing.')
    if not (run_dir / 'by_major').is_dir() or not any((run_dir / 'by_major').glob('*.csv')):
        raise PublishError(f'{run_dir}: by_major views are missing.')
    expected = result.get('run_metadata', {}).get('input_sha256')
    if expected:
        snapshot = json.loads((run_dir / 'input_snapshot.json').read_text(encoding='utf-8'))
        if _fingerprint(snapshot) != expected:
            raise PublishError(
                f'{run_dir}: input_snapshot.json does not match the input fingerprint in result.json.'
            )
        if snapshot.get('schema_version') == '2.0':
            check_saved_timetable(snapshot, result)


def _publish_plan(run_dir, out, reports_destination, timetable):
    """List every (source, destination) pair; result.json goes last."""
    pairs = [
        (run_dir / 'timetable.csv', timetable),
        (run_dir / 'input_snapshot.json', out / 'input_snapshot.json'),
    ]
    # Published next to the timetable. Runs from before a file existed do not have it.
    pairs += [
        (run_dir / name, timetable.parent / name)
        for name in (NOT_OFFERED, TIMETABLE_JSON)
        if (run_dir / name).is_file()
    ]
    pairs += [(path, out / 'by_major' / path.name) for path in sorted((run_dir / 'by_major').glob('*.csv'))]
    pairs += [
        (path, out / 'by_teacher' / path.name) for path in sorted((run_dir / 'by_teacher').glob('*.csv'))
    ]
    reports = run_dir / 'reports'
    if reports.is_dir():
        pairs += [
            (path, reports_destination / path.relative_to(reports))
            for path in sorted(reports.rglob('*'))
            if path.is_file()
        ]
    pairs.append((run_dir / 'result.json', out / 'result.json'))
    return pairs


def _sibling(path, suffix):
    return path.with_name(path.name + suffix)


def _write_json(path, value):
    temporary = _sibling(path, STAGED)
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(temporary, path)


def _rollback(journal):
    """Put back every file the interrupted publish replaced or removed."""
    for entry in reversed(journal['files']):
        destination = Path(entry['destination'])
        backup = _sibling(destination, PREVIOUS)
        _sibling(backup, STAGED).unlink(missing_ok=True)
        if entry['had_previous']:
            if backup.exists():
                os.replace(backup, destination)
        elif entry['new'] and destination.exists():
            destination.unlink()
        staged = _sibling(destination, STAGED)
        if staged.exists():
            staged.unlink()
    for name in ('PUBLISHED_RUN.txt', MANIFEST):
        path = Path(journal['out']) / name
        backup = _sibling(path, PREVIOUS)
        _sibling(backup, STAGED).unlink(missing_ok=True)
        if backup.exists():
            os.replace(backup, path)
        elif not journal['markers_existed'][name]:
            path.unlink(missing_ok=True)
        _sibling(path, STAGED).unlink(missing_ok=True)


def recover_interrupted_publish(out, reports_destination=None, timetable=None):
    public = Path(timetable or Path(out) / 'timetable.csv').resolve()
    with state_lock(public.parent.parent, f'.{public.parent.name}.massar-publish.lock'), state_lock(out):
        return _recover(Path(out), reports_destination, timetable)


def _recover(out, reports_destination=None, timetable=None):
    """If an earlier publish was interrupted, restore the previously active files."""
    path = Path(out) / JOURNAL
    if not path.exists():
        return False
    journal = json.loads(path.read_text(encoding='utf-8'))
    if Path(journal['out']).resolve() != out.resolve():
        raise PublishError('Publish journal belongs to a different directory.')
    # Reconstruct the allowed paths from immutable run artifacts in this store.
    if reports_destination is None:
        reports_destination = out.parent / journal.get('reports_relative', out.name + '/reports')
        if not reports_destination.resolve().is_relative_to(out.parent.resolve()):
            raise PublishError('Pass the original reports directory to recover this publication.')
    if timetable is None:
        timetable = out.parent / journal.get('timetable_relative', out.name + '/timetable.csv')
        if not timetable.resolve().is_relative_to(out.parent.resolve()):
            raise PublishError('Pass the original timetable path to recover this publication.')
    allowed = set()
    for run in (out / 'runs').iterdir():
        if run.is_dir():
            for _, dest in _publish_plan(
                run, out, reports_destination or out / 'reports', timetable or out / 'timetable.csv'
            ):
                allowed.add(dest.resolve())
    if any(Path(e['destination']).resolve() not in allowed for e in journal['files']):
        raise PublishError('Recovery needs the original output and reports directories.')
    _rollback(journal)
    path.unlink()
    print(
        f'Recovered from an interrupted publish in {out}; the previous timetable is active again.', flush=True
    )
    return True


def _same_table(active, archived):
    """True when the active timetable holds exactly the archived rows.

    Reordering columns (for example in a spreadsheet) is not an edit: the same cells
    under the same headers are kept. Any changed, added or removed cell is an edit.
    """
    active, archived = Path(active).read_bytes(), Path(archived).read_bytes()
    if active == archived:
        return True

    def rows(raw):
        try:
            reader = csv.reader(io.StringIO(raw.decode('utf-8-sig'), newline=''))
            header = next(reader)
            return sorted(header), [sorted(zip(header, row, strict=False)) for row in reader]
        except (UnicodeDecodeError, StopIteration, csv.Error):
            return None

    parsed = rows(active)
    return parsed is not None and parsed == rows(archived)


def check_replaceable(out: Path, timetable: Path, replace_edited: bool = False) -> None:
    """Raise :class:`PublishError` when the active timetable is not the one this store published
    (edited by hand, or published on another computer). Checked before the search too, so a run
    of hours is not refused at its end."""
    if replace_edited or not timetable.exists():
        return
    marker = out / 'PUBLISHED_RUN.txt'
    if not marker.is_file():
        raise PublishError(
            f'{timetable} was not published on this computer (a new clone, or a file put there by hand). '
            'Use --replace-edited to let this run replace it.'
        )
    archived = out / 'runs' / marker.read_text(encoding='utf-8').strip() / 'timetable.csv'
    if not archived.is_file() or not _same_table(timetable, archived):
        raise PublishError(
            'Active timetable differs from its archived export. Save edits or use --replace-edited.'
        )


def publish_run(
    run_dir: Path,
    out: Path,
    reports_destination: Path,
    *,
    timetable: Path | None = None,
    replace_edited: bool = False,
) -> None:
    public = Path(timetable or Path(out) / 'timetable.csv').resolve()
    with state_lock(public.parent.parent, f'.{public.parent.name}.massar-publish.lock'), state_lock(out):
        return _publish(
            Path(run_dir),
            Path(out),
            Path(reports_destination),
            Path(timetable or Path(out) / 'timetable.csv'),
            replace_edited,
        )


def _publish(run_dir, out, reports_destination, timetable, replace_edited):
    """Promote a validated run so that every active file comes from that one run.

    Nothing active changes until the run is verified and all copies are staged. The
    swap is journaled: if it fails, or the process dies mid-swap, the previous files
    are restored (immediately, or by :func:`recover_interrupted_publish` on the next
    run). Generated files from the previous publish that this run did not produce
    are removed; files never generated by Massar (such as READMEs and inputs) are kept.
    """
    run_dir, out, reports_destination = Path(run_dir), Path(out), Path(reports_destination)
    out.mkdir(parents=True, exist_ok=True)
    _recover(out, reports_destination, timetable)
    verify_run(run_dir)
    pairs = _publish_plan(run_dir, out, reports_destination, timetable or out / 'timetable.csv')
    destinations = {str(destination) for _, destination in pairs}
    manifest_path = out / MANIFEST
    stale = []
    marker = out / 'PUBLISHED_RUN.txt'
    if marker.is_file():
        name = marker.read_text().strip()
        if Path(name).name != name or name in ('.', '..'):
            raise PublishError('Invalid published run marker.')
        previous = out / 'runs' / name
        if previous.is_dir():
            stale = [
                dest
                for _, dest in _publish_plan(previous, out, reports_destination, timetable)
                if str(dest) not in destinations and dest.is_file()
            ]
    check_replaceable(out, timetable, replace_edited)

    # The previous commit may have completed just before its backup cleanup.
    for destination in [*(d for _, d in pairs), *stale, marker, manifest_path]:
        _sibling(destination, PREVIOUS).unlink(missing_ok=True)
    staged = []
    try:
        for source, destination in pairs:
            destination.parent.mkdir(parents=True, exist_ok=True)
            target = _sibling(destination, STAGED)
            shutil.copyfile(source, target)
            staged.append(target)
    except BaseException:
        for target in staged:
            target.unlink(missing_ok=True)
        raise
    journal = dict(
        out=str(out),
        run=run_dir.name,
        reports_relative=os.path.relpath(reports_destination, out.parent),
        timetable_relative=os.path.relpath(timetable, out.parent),
        markers_existed={name: (out / name).exists() for name in ('PUBLISHED_RUN.txt', MANIFEST)},
        files=(
            [dict(destination=str(d), had_previous=d.exists(), new=True) for _, d in pairs]
            + [dict(destination=str(d), had_previous=True, new=False) for d in stale]
        ),
    )
    _write_json(out / JOURNAL, journal)
    try:
        for entry in journal['files']:
            destination = Path(entry['destination'])
            if entry['had_previous']:
                backup = _sibling(destination, PREVIOUS)
                if entry['new']:
                    # A reader opening the public CSV always sees a complete file.
                    temporary_backup = _sibling(backup, STAGED)
                    shutil.copyfile(destination, temporary_backup)
                    os.replace(temporary_backup, backup)
                else:
                    os.replace(destination, backup)
            if entry['new']:
                os.replace(_sibling(destination, STAGED), destination)
        for name in ('PUBLISHED_RUN.txt', MANIFEST):
            if (out / name).exists():
                backup = _sibling(out / name, PREVIOUS)
                temporary = _sibling(backup, STAGED)
                shutil.copyfile(out / name, temporary)
                os.replace(temporary, backup)
        _write_json(
            manifest_path,
            dict(run=run_dir.name, files=sorted(str(source.relative_to(run_dir)) for source, _ in pairs)),
        )
        staged_marker = _sibling(marker, STAGED)
        staged_marker.write_text(run_dir.name + '\n', encoding='utf-8')
        os.replace(staged_marker, marker)
    except BaseException:
        _rollback(journal)
        (out / JOURNAL).unlink(missing_ok=True)
        raise
    (out / JOURNAL).unlink()  # Commit point: the new run is now the active one.
    for entry in journal['files']:
        _sibling(Path(entry['destination']), PREVIOUS).unlink(missing_ok=True)
    for name in ('PUBLISHED_RUN.txt', MANIFEST):
        _sibling(out / name, PREVIOUS).unlink(missing_ok=True)


def prune_runs(base: Path, keep: int = RUN_HISTORY) -> None:
    """Delete the oldest run folders, keeping the newest ``keep`` and the published one."""
    runs = Path(base) / 'runs'
    if not runs.is_dir():
        return
    marker = Path(base) / 'PUBLISHED_RUN.txt'
    published = marker.read_text(encoding='utf-8').strip() if marker.exists() else None
    folders = sorted((p for p in runs.iterdir() if p.is_dir()), key=lambda p: p.name)
    for folder in folders[:-keep] if keep else folders:
        if folder.name != published:
            shutil.rmtree(folder)


def run_store(root: Path, out: Path) -> Path:
    """Return the folder that keeps the run history and reports for the output folder ``out``.

    The default output (``massar_data/output/college/``) keeps its runs in private state
    ($MASSAR_STATE_DIR, otherwise ~/.local/state/massar/<checkout id>/college_output, the name
    it had when the timetable was published in ``college_optimizer/college_output/``); an
    external output keeps them next to itself.
    """
    root, out = Path(root).resolve(), Path(out).resolve()
    state_home = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state'))
    checkout_id = hashlib.sha256(os.fsencode(root)).hexdigest()[:16]
    private = (
        Path(os.environ.get('MASSAR_STATE_DIR', state_home / 'massar' / checkout_id)).expanduser().resolve()
    )
    if out == DEFAULT_OUTPUT.resolve():
        return private / 'college_output'
    if out.is_relative_to(root) or 'MASSAR_STATE_DIR' in os.environ:
        output_id = hashlib.sha256(os.fsencode(out)).hexdigest()[:16]
        return private / f'{out.name}-{output_id}'
    return out.parent / 'extra information' / out.name


def previous_solution(out: Path, input_sha256: str, exact: bool = False) -> Result | None:
    """Load the newest validated run as a starting point.

    Each run continues from the latest timetable, whether or not it was published.
    When the input changed (for example teacher settings), the planner re-checks the
    previous sections and student assignments against the new input and ignores them
    if they no longer fit, so an old timetable can never weaken a result. Without any
    starting point, a large search from scratch may need much more time. With
    ``exact`` (fixed sections or an exact replay) only the published run is used.
    """
    published = None
    marker = out / 'PUBLISHED_RUN.txt'
    if marker.is_file():
        name = marker.read_text().strip()
        need(name not in ('', '.', '..') and Path(name).name == name, 'Invalid published run marker.')
        published = out / 'runs' / name
    if exact:
        runs = [published] if published else []
    else:
        # Run folders are named by their UTC start time, so the newest sorts first here.
        folder = out / 'runs'
        runs = sorted((p for p in folder.iterdir() if p.is_dir()), reverse=True) if folder.is_dir() else []
    for run in runs:
        path = run / 'result.json'
        if not path.is_file():
            continue
        candidate = json.loads(path.read_text(encoding='utf-8'))
        validation = candidate.get('validation') or {}
        if not candidate.get('has_solution') or validation.get('hard_rule_violations', 1) != 0:
            continue
        same = candidate.get('run_metadata', {}).get('input_sha256') == input_sha256
        if exact and not same:
            return None
        print(
            f'Starting from {len(candidate.get("planned_sections", []))} validated sections'
            + ('.' if same else f' of run {run.name} (input changed; re-checked before use).'),
            flush=True,
        )
        return candidate if same else dict(candidate, hint_only=True)
    if not exact:
        print(
            'No earlier timetable to start from. A first run can need 10 minutes or more; '
            'raise time_limit_minutes in massar_data/input/limits.json if it stops without a timetable.',
            flush=True,
        )
    return None
