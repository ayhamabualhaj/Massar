"""Give every graduation project team one qualified supervisor.

Department rule: supervising a team counts as one weekly teaching hour, and a teacher
supervises at most three teams (fifteen students). Rows written by hand in
settings/operations.json under ``supervision`` are kept and count toward the
three-team limit.

Supervisors are chosen after the timetable is solved, from each teacher's actual
teaching hours, so supervision fills teachers' base loads before anyone gets extra
hours and never exceeds a weekly limit. The chosen rows are saved in the run's
result (``result['supervision']``) rather than in its input, so an unchanged input
still matches earlier runs and their timetables can be reused.
"""
from collections import defaultdict

from ortools.sat.python import cp_model

from massar.validation import need
from .room_free import PROJECT_SUPERVISION_MINUTES, PROJECT_TEAMS_PER_TEACHER, is_graduation_project


def project_teams(data):
    return [s for s in data['sections'] if is_graduation_project(s) and s.get('students')]


def all_supervision(data, result=None):
    """Hand-written rows from the input plus the rows chosen for this run."""
    return list(data.get('supervision', [])) + list((result or {}).get('supervision', []))


def with_result_supervision(data, result):
    """The input as reports and checks see it once this run's supervisors are added."""
    if not (result or {}).get('supervision'):
        return data
    return dict(data, supervision=all_supervision(data, result))


def _pending(data):
    manual = {row['section_id'] for row in data.get('supervision', [])}
    teams = project_teams(data)
    ids = {team['id'] for team in teams}
    taken = defaultdict(int)
    for row in data.get('supervision', []):
        if row['section_id'] in ids:
            taken[row['teacher_id']] += 1
    return [team for team in teams if team['id'] not in manual], taken


def _shortage(pending, taken):
    """Name each project course whose teams exceed its qualified teachers' remaining limit."""
    by_course = defaultdict(list)
    for team in pending:
        by_course[team['course_code']].append(team)
    messages = []
    for code, teams in sorted(by_course.items()):
        teachers = sorted({tid for team in teams for tid in team.get('teacher_ids') or ()})
        room = sum(max(0, PROJECT_TEAMS_PER_TEACHER - taken[tid]) for tid in teachers)
        if len(teams) > room:
            students = sum(team['students'] for team in teams)
            messages.append(
                f"{code}: {students} students form {len(teams)} teams, but its qualified "
                f"supervisors ({', '.join(teachers) or 'none'}) can take only {room} more "
                f"(at most {PROJECT_TEAMS_PER_TEACHER} teams each).")
    return messages


def _solve(pending, taken, room_minutes=None, base_minutes=None):
    """Choose one supervisor per team; return rows, or None if no choice fits."""
    model = cp_model.CpModel()
    choices = {}
    teams_of = defaultdict(list)
    for team in pending:
        options = list(team.get('teacher_ids') or ())
        if not options:
            return None
        for tid in options:
            choices[team['id'], tid] = model.new_bool_var(f"supervise@{team['id']}@{tid}")
            teams_of[tid].append(choices[team['id'], tid])
        model.add_exactly_one(choices[team['id'], tid] for tid in options)
    largest = model.new_int_var(0, PROJECT_TEAMS_PER_TEACHER, 'most_teams')
    extra = []
    for tid, chosen in teams_of.items():
        model.add(taken[tid] + sum(chosen) <= largest)
        minutes = PROJECT_SUPERVISION_MINUTES * sum(chosen)
        if room_minutes is not None and room_minutes.get(tid) is not None:
            model.add(minutes <= room_minutes[tid])
        if base_minutes is not None and base_minutes.get(tid) is not None:
            over = model.new_int_var(0, PROJECT_SUPERVISION_MINUTES * PROJECT_TEAMS_PER_TEACHER, f'extra@{tid}')
            model.add(over >= minutes - base_minutes[tid])
            extra.append(over)
    model.add(largest <= PROJECT_TEAMS_PER_TEACHER)
    # Extra hours come last, as in the department load rules; then share teams evenly.
    model.minimize(1000 * sum(extra) + largest)
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.max_time_in_seconds = 30.0
    if solver.solve(model) not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    return [dict(section_id=team['id'], teacher_id=tid, weekly_minutes=PROJECT_SUPERVISION_MINUTES)
            for team in pending for tid in team['teacher_ids'] if solver.value(choices[team['id'], tid])]


def check_project_supervisors(data):
    """Stop early when a project has more teams than its marked supervisors may take."""
    if not data.get('teachers_enabled'):
        return
    pending, taken = _pending(data)
    for team in pending:
        need(team.get('teacher_ids'), f"{team['id']}: no teacher is qualified to supervise this project.")
    if pending and _solve(pending, taken) is None:
        reasons = ' '.join(_shortage(pending, taken)) or 'the shared supervisors cannot cover every team.'
        need(False, 'Graduation project supervision is impossible: ' + reasons
             + ' Mark more supervisors with 1 in settings/teachers/faculty_courses/.')


def assign_project_supervision(data, result):
    """Add this run's supervisors to a solved result and check the whole timetable again."""
    if not data.get('teachers_enabled') or not result.get('has_solution') or 'supervision' in result:
        return
    pending, taken = _pending(data)
    if not pending:
        return
    teaching = defaultdict(int)
    for assignment in result['assignments']:
        if assignment.get('teacher_id'):
            teaching[assignment['teacher_id']] += sum(m['end'] - m['start'] for m in assignment['meetings'])
    for row in data.get('supervision', []):
        teaching[row['teacher_id']] += row['weekly_minutes']
    room, base = {}, {}
    for teacher in data.get('teachers', []):
        tid = teacher['id']
        limits = [teacher['max_weekly_minutes']] if teacher.get('max_weekly_minutes') is not None else []
        if teacher.get('base_weekly_minutes') is not None:
            limits.append(teacher['base_weekly_minutes'] + (teacher.get('max_extra_minutes') or 0))
            base[tid] = max(0, teacher['base_weekly_minutes'] - teaching[tid])
        if limits:
            room[tid] = max(0, min(limits) - teaching[tid])
    rows = _solve(pending, taken, room, base)
    if rows is None:
        result.update(has_solution=False, status='UNKNOWN', diagnostics=result['diagnostics'] + [
            'The timetable was found, but graduation project teams cannot all be supervised within '
            'the teachers\' weekly limits (one hour per team, at most three teams each). Mark more '
            'supervisors in settings/teachers/faculty_courses/ or raise max_extra_hours.'])
        return
    result['supervision'] = rows
    from massar.scheduling.checker import inspect_solution
    from massar.sections import planned_data
    from massar.validation import prepare
    validation = inspect_solution(prepare(planned_data(with_result_supervision(data, result), result)),
                                  result['assignments'])
    result['validation'] = validation
    if not validation['valid']:
        result.update(has_solution=False, status='VALIDATION_FAILED',
                      diagnostics=result['diagnostics'] + validation['errors'])
