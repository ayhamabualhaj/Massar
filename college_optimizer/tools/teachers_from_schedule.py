"""Rebuild settings/teachers/faculty_courses/ from the real university schedule.

Run from the project folder:  .venv/bin/python tools/teachers_from_schedule.py

Every teacher's file gets can_teach = 1 only for:

* real: a course the teacher taught in the real schedule (matched by course code,
  or by identical course name for courses renumbered in the new study plans);
* lab: a lab nobody taught goes to the teachers of its lecture;
* added: at most ADDED_PER_TEACHER courses nobody taught, from the teacher's own
  major (the major of most of the courses they taught). Courses with students this
  term are covered first and get two teachers when places remain. Cyber security
  courses overflow to Computer Science teachers, since only one teacher taught
  cyber security courses.

Everything else is 0. The choices are listed in
extra information/teatchers/faculty_course_choices.csv for review.
"""
import csv
import io
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEDULE = ROOT / 'extra information/university_schedule/real_university_schedule.tsv'
FOLDER = ROOT / 'settings/teachers/faculty_courses'
REPORT = ROOT / 'extra information/teatchers/faculty_course_choices.csv'
ADDED_PER_TEACHER = 2
MAJORS = {'0612': 'CS', '0613': 'CIS', '0614': 'SE', '0615': 'AI', '0616': 'CYBER'}
# A major with too few teachers of its own borrows from the closest major.
NEAREST = {'CYBER': 'CS', 'AI': 'CS', 'CIS': 'SE', 'SE': 'CIS', 'CS': 'CIS'}
FACULTY_FOLDERS = ('Faculty Requirements', 'Faculty-College Elective Courses', 'Major Elective Courses')


def _name(text):
    return ' '.join(text.replace('.', ' . ').split())


def _rows(path, delimiter=','):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream, delimiter=delimiter))


def _demand():
    """Students per course in the latest run, so courses with students are covered first."""
    state = Path.home() / '.local/state/massar'
    snapshots = sorted(state.glob('*/massar_v2_output/runs/*/input_snapshot.json'))
    if not snapshots:
        return Counter()
    demand = Counter()
    for section in json.loads(snapshots[-1].read_text(encoding='utf-8')).get('sections', []):
        if section.get('status') == 'scheduled':
            demand[section['course_code']] += section.get('students') or 0
    return demand


def choices():
    catalog = _rows(ROOT / 'settings/courses/All Courses/courses.csv')
    outside = json.loads((ROOT / 'settings/external.json').read_text(encoding='utf-8-sig'))['courses']
    faculty = {r['course_code']: r['course_name'] for r in catalog
               if r['category_folder'] in FACULTY_FOLDERS and r['course_code'] not in outside}
    teachers = {_name(r['teacher_name']): r['teacher_id'] for r in _rows(ROOT / 'settings/teachers/teachers.csv')}
    by_name = defaultdict(set)
    for code, name in faculty.items():
        by_name[_name(name)].add(code)

    chosen = {}  # (course, teacher) -> reason
    for row in _rows(SCHEDULE, '\t'):
        tid = teachers.get(_name(row['المدرس']))
        if not tid:
            continue  # For example a placeholder such as هـ . ت.
        code = row['رقم المادة'].strip()
        if code in faculty:
            chosen.setdefault((code, tid), 'real')
            continue
        # A course renumbered in the new study plans keeps its name.
        for renamed in by_name.get(_name(row['اسم المادة']), ()):
            chosen.setdefault((renamed, tid), f'real (old code {code})')
    taught = defaultdict(set)
    for code, tid in chosen:
        taught[code].add(tid)
    for code, name in faculty.items():
        if code not in taught and name.startswith('مختبر '):
            for lecture in by_name.get(_name(name[len('مختبر '):]), ()):
                for tid in sorted(taught.get(lecture, ())):
                    chosen.setdefault((code, tid), f'lab of {lecture}')
    taught = defaultdict(set)
    for code, tid in chosen:
        taught[code].add(tid)

    majors = defaultdict(Counter)
    for code, tid in chosen:
        majors[tid][MAJORS[code[:4]]] += 1
    own = {tid: counts.most_common(1)[0][0] for tid, counts in majors.items()}
    load = Counter(tid for _, tid in chosen)
    added = Counter()
    demand = _demand()
    untaught = sorted((c for c in faculty if c not in taught), key=lambda c: (-demand[c], c))

    def pick(code, exclude):
        major = MAJORS[code[:4]]
        candidates = [t for t in own if added[t] < ADDED_PER_TEACHER and t not in exclude]
        rank = lambda t: (own[t] != major, own[t] != NEAREST[major] and not majors[t][major],
                          -majors[t][major], added[t], load[t], t)
        return min(candidates, key=rank, default=None)

    for rounds in (1, 2):
        for code in untaught:
            if rounds == 2 and not demand[code]:
                continue  # A second teacher only where there are students this term.
            tid = pick(code, taught[code])
            if tid is not None:
                chosen[code, tid] = f'added ({own[tid]} teacher, {MAJORS[code[:4]]} course)'
                taught[code].add(tid)
                added[tid] += 1
    return faculty, chosen, own, demand


def main():
    faculty, chosen, own, demand = choices()
    for path in sorted(FOLDER.glob('*.csv')):
        tid = path.name.split(' ')[0]
        raw = path.read_bytes()
        newline = '\r\n' if b'\r\n' in raw else '\n'
        rows = list(csv.reader(io.StringIO(raw.decode('utf-8-sig'))))
        for row in rows[1:]:
            row[2] = '1' if (row[0], tid) in chosen else '0'
        out = io.StringIO()
        csv.writer(out, lineterminator=newline).writerows(rows)
        path.write_bytes(b'\xef\xbb\xbf' + out.getvalue().encode())
    names = {r['teacher_id']: r['teacher_name'] for r in _rows(ROOT / 'settings/teachers/teachers.csv')}
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    with REPORT.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['course_code', 'course_name', 'teacher_id', 'teacher_name', 'teacher_major',
                         'students_this_term', 'reason'])
        for (code, tid), reason in sorted(chosen.items()):
            writer.writerow([code, faculty[code], tid, names[tid], own.get(tid, ''), demand[code], reason])
    uncovered = sorted(c for c in faculty if not any(code == c for code, _ in chosen))
    kinds = Counter(reason.split(' ')[0] for reason in chosen.values())
    print(f"Choices: {dict(kinds)}; courses without a teacher: {uncovered or 'none'}")
    print(f'Review: {REPORT.relative_to(ROOT)}')


if __name__ == '__main__':
    main()
