"""How full the sections are: students against the seats of the rooms they were given."""

from collections import defaultdict


def section_fill(data, result):
    """Fill of every section with a room, overall and split by courses with one or several sections.

    A course with one section can only fill its room as far as its own students allow, so
    its fill is shown apart from the courses whose sections the run could size.
    Returns {'all' | 'several_sections' | 'one_section': {sections, students, seats, percent}}.
    """
    if not result.get('has_solution'):
        return {}
    sections = {s['id']: s for s in result.get('planned_sections', data['sections'])}
    # The college's own rooms; rooms of other departments are not the college's to fill.
    seats = {room['id']: room['capacity'] for room in data['rooms'] if room.get('location') != 'outside_it'}
    rows = []
    for assignment in result['assignments']:
        room = assignment.get('room_id')
        if room not in seats:
            continue
        for sid in assignment.get('source_ids', [assignment['event_id']]):
            if sid in sections:
                rows.append((sections[sid]['course_code'], sections[sid]['students'], seats[room]))
    count = defaultdict(int)
    for code, _, _ in rows:
        count[code] += 1
    parts = {
        'all': rows,
        'several_sections': [r for r in rows if count[r[0]] > 1],
        'one_section': [r for r in rows if count[r[0]] == 1],
    }
    report = {}
    for name, part in parts.items():
        students, total = sum(r[1] for r in part), sum(r[2] for r in part)
        report[name] = dict(
            sections=len(part),
            students=students,
            seats=total,
            percent=round(100 * students / total, 1) if total else None,
        )
    return report


def fill_line(report):
    """One line for the run's console summary."""
    if not report:
        return ''
    labels = (('all', 'all'), ('several_sections', 'courses with several sections'), ('one_section', 'courses with one section'))
    return 'Section fill: ' + '; '.join(
        f'{label} {report[name]["percent"]}% ({report[name]["students"]}/{report[name]["seats"]} seats, '
        f'{report[name]["sections"]} sections)'
        for name, label in labels
        if report[name]['sections']
    )
