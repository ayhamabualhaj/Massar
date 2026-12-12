"""Choose the courses each student will take next term, before any timetable exists.

The college timetable can be built from student records instead of a forecast
(``demand_source,students`` in college_optimizer/settings/rules.csv). Each record is turned
into a course list with the planner's own rules (eligibility and the term load).

The college optimizer (``--requests``) is not given those exact lists: hundreds of different
lists are too hard to fit in one week. Instead, students are grouped by major and study year.
In each group, every course counts the students whose own course list holds it (the
students who could take it, up to their largest load, decide only which courses are core).
``registration_percent`` in rules.csv is no longer used here: the exact lists are the demand.
Each group's courses are then sent as nested requests: the most registered courses together, the fewer registered ones added on top for fewer students. The
exact lists are kept for ``check.py``, which tests every student against the new timetable.

Only a student's major and record are used; personal settings such as requested courses or
credit limits are for planning one student's week, not for the college's demand.
"""
import argparse
import csv
import json
import random
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from itertools import combinations
from pathlib import Path

from .eligibility import assess
from .loader import DEFAULT_COLLEGE, Timetable, _catalog, classify, read_json
from .request import parse_request, resolve_load

STUDENT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_STUDENTS = STUDENT_DIR / "students" / "mock"
DEFAULT_OUTPUT = STUDENT_DIR / "output" / "course_requests.json"
MAJOR_ELECTIVE = "تخصص اختياري"
MAJOR_REQUIRED = ("كلية إجباري", "تخصص إجباري")
# Regular students do not all take the same college load: the college hours each one aims
# for are drawn from these shares. The draw is seeded by the student's name, so a student
# always gets the same target; change SEED for a different mix.
COLLEGE_TARGET_SHARES = {9: 30, 12: 50, 15: 20}
# The same for courses taught outside the college (calculus, physics, English, ...): some
# terms have none, others one, two or three. College courses are chosen first.
OUTSIDE_HOURS_SHARES = {0: 30, 3: 40, 6: 20, 9: 10}
SEED = 2026
# One request of the college holds at most MAX_REQUEST_HOURS of courses (the largest term load).
MAX_REQUEST_HOURS = 18
# A course is core for a major and year when at least this percent of its students could
# take it; only core courses are kept free of clashes with each other.
CORE_SHARE = 50
# Course pairs outside one request that many students want together: the college is asked to
# keep the heaviest MAX_CLASH_PAIRS of them (with at least MIN_CLASH_STUDENTS) at other times.
MAX_CLASH_PAIRS = 300
MIN_CLASH_STUDENTS = 5


@dataclass(frozen=True)
class Catalog:
    """The degree plans with no sections, and the college facts the course choice needs."""

    table: Timetable
    kinds: dict[str, str]              # code -> lab, field_training or graduation_project
    timetable_courses: frozenset[str]  # courses the college timetable schedules
    elective_credits: int              # major-elective hours every student needs
    plan_hours: dict[str, int]         # program -> hours needed to graduate


@dataclass(frozen=True)
class Choice:
    courses: tuple[str, ...]  # every chosen college and related course
    hours: int                # their credit hours
    rule: str                 # the term-load rule that set the hours ("graduated" if none)


def load_catalog(college=DEFAULT_COLLEGE):
    """Read the plans, course types, outside courses and the enabled courses of the college."""
    college = Path(college)
    names, credits, programs, scope = _catalog(college)
    external = read_json(college / "data/external.json").get("courses", {})
    forecast = read_json(college / "data/forecast.json")
    types = classify(programs, scope, external)
    table = Timetable({}, credits, names, {}, programs=programs, scheduling_scope=scope,
                      course_types=types)
    with (college / "settings/courses.csv").open(encoding="utf-8-sig", newline="") as stream:
        enabled = {row["course_code"] for row in csv.DictReader(stream)
                   if row["enabled"].strip() == "1"}
    outside_plan = forecast["major_elective_credits"] + forecast["university_elective_credits"]
    plan_hours = {program: sum(row["credit_hours"] for row in rows.values()
                               if row["category"].endswith("إجباري")) + outside_plan
                  for program, rows in programs.items()}
    return Catalog(table, read_json(college / "data/course_types.json"),
                   frozenset(c for c in enabled if types.get(c, "college") == "college"),
                   forecast["major_elective_credits"], plan_hours)


def study_year(completed_hours):
    """Year 1 to 4 from completed hours (about 33 hours a year)."""
    return min(4, completed_hours // 33 + 1)


def _with_partners(code, concurrent):
    """The course and every course that must be registered with it (a lecture and its lab)."""
    unit, stack = [], [code]
    while stack:
        current = stack.pop()
        if current not in unit:
            unit.append(current)
            stack.extend(concurrent.get(current, ()))
    return unit


def _draw(name, kind, shares):
    draw = random.Random(f"{SEED}:{kind}:{name}")
    return draw.choices(list(shares), weights=list(shares.values()))[0]


def college_target(name):
    """The college hours this student aims for in a regular term (repeatable per name)."""
    return _draw(name, "college", COLLEGE_TARGET_SHARES)


def outside_hours(name):
    """The most hours of outside-college courses this student takes in a regular term."""
    return _draw(name, "outside", OUTSIDE_HOURS_SHARES)


def choose_courses(catalog, request, elective_counts, target=None, outside=None):
    """Pick next term's courses: failed courses, then required ones, then electives.

    The term load comes from the planner's rules (first year, regular or final term).
    Required courses go in plan order: lower course level first, then the courses that
    open the most others. Electives go to the least chosen first, so students spread
    evenly over them; ``elective_counts`` carries that count from student to student.
    ``target`` replaces the usual college target (12 hours) of a regular term, and
    ``outside`` limits its outside-college hours: college courses are then chosen first,
    and outside courses fill the term after them, up to that limit.
    Field training is taken alone, once nothing else is left to study.
    """
    table, kinds = catalog.table, catalog.kinds
    program = table.programs[request.program_id]
    academic = assess(table, request)
    done = academic.completed_hours
    remaining = catalog.plan_hours[request.program_id] - done
    if remaining <= 0:
        return Choice((), 0, "graduated")
    request = resolve_load(replace(request, remaining_hours=remaining), done)
    if target is not None and request.load_rule == "regular":
        request = replace(request, target_credits=target)
    passed = request.passed_courses
    electives_needed = catalog.elective_credits - sum(
        program[c]["credit_hours"] for c in passed
        if c in program and program[c]["category"] == MAJOR_ELECTIVE)

    training = [c for c in academic.eligible if kinds.get(c) == "field_training"]
    left = [c for c, row in program.items() if row["category"] in MAJOR_REQUIRED
            and c not in passed and kinds.get(c) != "field_training"]
    if training and not left and electives_needed <= 0:
        code = training[0]
        return Choice((code,), table.credits[code], request.load_rule)

    unlocks = Counter(r["course_code"] for row in program.values() for r in row["requirements"])

    def plan_order(code):
        level = int(code[4]) if code[4:5].isdigit() else 9
        return level, -unlocks[code], code

    def offered(code):
        # A college course switched off in courses.csv cannot be registered this term.
        return (table.course_types.get(code, "college") != "college"
                or code in catalog.timetable_courses)

    candidates = [c for c in academic.eligible if kinds.get(c) != "field_training"
                  and all(offered(p) for p in _with_partners(c, academic.concurrent))]
    retakes = sorted((c for c in candidates if c in request.retake_courses), key=plan_order)
    required = sorted((c for c in candidates if program[c]["category"].endswith("إجباري")
                       and c not in request.retake_courses), key=plan_order)
    electives = sorted((c for c in candidates if program[c]["category"] == MAJOR_ELECTIVE
                        and c not in request.retake_courses),
                       key=lambda c: (elective_counts[c], plan_order(c)))

    def is_college(code):
        return table.course_types.get(code, "college") == "college"

    college_max = request.college_limits[1] if request.college_limits else request.max_credits
    split = outside is not None and request.load_rule == "regular"
    chosen, totals = [], Counter()  # hours, college, outside, elective

    def take(codes, group, done):
        for code in codes:
            if done():
                return
            if group == "elective" and totals["elective"] >= electives_needed:
                return
            unit = [c for c in _with_partners(code, academic.concurrent) if c not in chosen]
            if not unit:
                continue
            added = sum(table.credits[c] for c in unit)
            added_college = sum(table.credits[c] for c in unit if is_college(c))
            if (totals["hours"] + added > request.max_credits
                    or totals["college"] + added_college > college_max
                    or (split and totals["outside"] + added - added_college > outside)):
                continue
            chosen.extend(unit)
            totals["hours"] += added
            totals["college"] += added_college
            totals["outside"] += added - added_college
            for c in unit:
                if program[c]["category"] == MAJOR_ELECTIVE:
                    totals["elective"] += table.credits[c]
                    elective_counts[c] += 1

    groups = (("retake", retakes), ("required", required), ("elective", electives))
    if split:
        # College courses up to the student's target first, then outside courses up to theirs.
        for group, codes in groups:
            take([c for c in codes if is_college(c)], group,
                 lambda: totals["college"] >= request.target_credits)
        for group, codes in groups:
            take([c for c in codes if not is_college(c)], group,
                 lambda: totals["outside"] >= outside)
    else:
        for group, codes in groups:
            take(codes, group, lambda: (totals["college"] if request.college_target
                                        else totals["hours"]) >= request.target_credits)
    return Choice(tuple(sorted(chosen)), totals["hours"], request.load_rule)


def read_students(folder):
    """Every student record in ``folder`` as (file name, record); only the major and record are kept."""
    students = []
    for path in sorted(Path(folder).glob("*.json")):
        row = read_json(path)
        if not isinstance(row, dict) or "program_id" not in row:
            raise ValueError(f"{path}: not a student record (no program_id).")
        record = {"program_id": row["program_id"],
                  "previously_enrolled": row.get("previously_enrolled", [])}
        try:
            parse_request(record)
        except ValueError as error:
            raise ValueError(f"{path}: {error}") from error
        students.append((path.stem, record))
    if not students:
        raise ValueError(f"No student records in {folder}.")
    return students


def course_requests(catalog, students):
    """Choose every student's courses, and build the college's requests per major and year.

    Returns (requests, choices). ``choices`` holds each student's own course list, as
    before. The requests count those lists per major and year; the courses each student could
    take (up to their largest load) decide which courses are core.

    Only a group's core courses (those at least CORE_SHARE percent of its students could take)
    are requested together, so the timetable keeps them free of clashes. Every other course
    is requested on its own, summed over all groups, with its lab or lecture partners: the
    timetable gives it enough seats, but may place it at the same time as another course a
    student wants. ``check.py`` shows which students that stops.
    """
    elective_counts, candidate_counts = Counter(), Counter()
    choices = {}
    could_take = defaultdict(Counter)  # (program, year) -> course -> students who could take it
    chosen = defaultdict(Counter)      # (program, year) -> course -> students whose list holds it
    group_sizes = Counter()
    partners = defaultdict(set)        # course -> courses that must be taken with it
    for name, record in students:
        request = parse_request(record)
        choice = choose_courses(catalog, request, elective_counts, college_target(name),
                                outside_hours(name))
        timetable = tuple(c for c in choice.courses if c in catalog.timetable_courses)
        choices[name] = (record, request, choice, timetable)
        # Everything the student could take this term: a target no load reaches, so only the
        # largest load stops the choice; outside courses are left out.
        candidates = choose_courses(catalog, request, candidate_counts, 999, 0)
        academic = assess(catalog.table, request)
        for code, required in academic.concurrent.items():
            partners[code].update(required)
        group = (request.program_id, study_year(academic.completed_hours))
        group_sizes[group] += 1
        could_take[group].update(c for c in candidates.courses if c in catalog.timetable_courses)
        chosen[group].update(timetable)
    requests = []
    credits = catalog.table.credits
    others = Counter()  # non-core course -> expected students over all groups
    for (program, year), counts in sorted(could_take.items()):
        # The students whose own list holds the course: check.py tests exactly those lists,
        # so fewer seats would leave some of them without one, and more would open sections
        # nobody needs. (An estimate from registration_percent of the students who could take
        # it was too few for first-year courses and too many for the rest.)
        registered = {c: chosen[program, year][c] for c in counts}
        alone = {c for c in registered if catalog.kinds.get(c) == "field_training"}
        for code in alone:
            # Field training is taken alone, by students with nothing else left to study: all
            # of them register for it, so it keeps its exact count.
            registered[code] = counts[code]
        for code in sorted(alone):
            if registered[code]:
                requests.append(dict(id=f"{program}_year{year}_{code}", students=registered[code],
                                     course_codes=[code]))
        core_from = group_sizes[program, year] * CORE_SHARE / 100
        core = {c: n for c, n in registered.items()
                if c not in alone and n and counts[c] >= core_from}
        for code, n in registered.items():
            if code not in alone and code not in core:
                others[code] += n
        levels = sorted(set(core.values()), reverse=True)
        # Nested requests: the core courses at or above each level, for the students between
        # it and the next level down. The most registered courses come first, and a request
        # holds at most MAX_REQUEST_HOURS, so no request asks for more than one term's load.
        for i, level in enumerate(levels):
            below = levels[i + 1] if i + 1 < len(levels) else 0
            codes = sorted((c for c, n in core.items() if n >= level), key=lambda c: (-core[c], c))
            chunks, hours = [[]], 0
            for code in codes:
                if chunks[-1] and hours + credits[code] > MAX_REQUEST_HOURS:
                    chunks.append([])
                    hours = 0
                chunks[-1].append(code)
                hours += credits[code]
            for j, chunk in enumerate(chunks, 1):
                requests.append(dict(id=f"{program}_year{year}_{i + 1:02d}_{j}",
                                     students=level - below, course_codes=sorted(chunk)))
    requests.extend(_single_course_requests(others, partners))
    _add_clash_weights(requests, choices)
    return requests, choices


def _add_clash_weights(requests, choices):
    """Tell the college which courses that are not requested together share students.

    For every pair of courses in different requests, count the students whose own course
    list holds both. The heaviest MAX_CLASH_PAIRS pairs with at least MIN_CLASH_STUDENTS go on
    the first request holding the first course, as ``avoid_clash_with`` entries
    {"course_codes": [first, second], "students": n}.
    The timetable then keeps such pairs apart where it can, but may still let them meet.
    """
    together = {frozenset(pair) for r in requests for pair in combinations(r["course_codes"], 2)}
    shared = Counter()
    for *_, timetable in choices.values():
        for pair in combinations(sorted(timetable), 2):
            if frozenset(pair) not in together:
                shared[pair] += 1
    heaviest = [(pair, n) for pair, n in shared.most_common(MAX_CLASH_PAIRS)
                if n >= MIN_CLASH_STUDENTS]
    home = {}
    for r in requests:
        for code in r["course_codes"]:
            home.setdefault(code, r)
    for (first, second), n in sorted(heaviest):
        home[first].setdefault("avoid_clash_with", []).append(
            dict(course_codes=[first, second], students=n))


def _single_course_requests(seats, partners):
    """One request per course (or per lecture with its lab), for the non-core seats.

    A lecture and its lab are requested together for the students both have; the rest of
    either one is requested on its own.
    """
    requests, done = [], set()
    for code in sorted(seats):
        if code in done:
            continue
        unit, stack = set(), [code]
        while stack:  # the course and every partner it is linked to, within these seats
            current = stack.pop()
            if current in seats and current not in unit:
                unit.add(current)
                stack.extend(partners.get(current, ()))
                stack.extend(c for c, linked in partners.items() if current in linked)
        done |= unit
        shared = min(seats[c] for c in unit)
        name = "_".join(sorted(unit))
        if shared:
            requests.append(dict(id=f"course_{name}", students=shared, course_codes=sorted(unit)))
        if len(unit) > 1:
            for c in sorted(unit):
                if seats[c] > shared:
                    requests.append(dict(id=f"course_{c}_only", students=seats[c] - shared,
                                         course_codes=[c]))
    return requests


def _write_choices(path, catalog, choices):
    """One row per student, to read and check the chosen courses."""
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["student", "program", "completed_hours", "load_rule", "hours",
                         "courses", "timetable_courses"])
        for name, (_, request, choice, timetable) in sorted(choices.items()):
            done = assess(catalog.table, request).completed_hours
            writer.writerow([name, request.program_id, done, choice.rule, choice.hours,
                             "; ".join(choice.courses), "; ".join(timetable)])


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Turn student records into course requests for the college timetable.")
    parser.add_argument("--students", type=Path, default=DEFAULT_STUDENTS,
                        help="folder of student records (default: students/mock)")
    parser.add_argument("--college", type=Path, default=DEFAULT_COLLEGE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT,
                        help="course requests JSON (default: output/course_requests.json)")
    args = parser.parse_args(argv)
    try:
        catalog = load_catalog(args.college)
        requests, choices = course_requests(catalog, read_students(args.students))
    except (OSError, ValueError, KeyError) as error:
        print(f"Course requests: {error}", file=sys.stderr)
        return 2
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(requests, ensure_ascii=False, indent=1) + "\n",
                           encoding="utf-8")
    table = args.output.with_name("course_choices.csv")
    _write_choices(table, catalog, choices)
    with_courses = sum(1 for *_, timetable in choices.values() if timetable)
    seats = sum(r["students"] * len(r["course_codes"]) for r in requests)
    print(f"Students: {len(choices)}; with timetable courses: {with_courses}; "
          f"requests: {len(requests)}; course seats: {seats}.")
    print(f"Course requests: {args.output}\nEach student's courses: {table}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
