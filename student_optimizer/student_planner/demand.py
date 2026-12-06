"""Choose the courses each student will take next term, before any timetable exists.

The college timetable can be built from student records instead of a forecast
(``demand_source,students`` in college_optimizer/settings/rules.csv). Each record is turned
into a course list with the planner's own rules (eligibility and the term load), and students
with the same list of timetable courses are grouped into one course request for the college
optimizer (``--requests``).

Only a student's major and record are used; personal settings such as requested courses or
credit limits are for planning one student's week, not for the college's demand.
"""
import argparse
import csv
import json
import sys
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path

from .eligibility import assess
from .loader import DEFAULT_COLLEGE, Timetable, _catalog, classify, read_json
from .request import parse_request, resolve_load

STUDENT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_STUDENTS = STUDENT_DIR / "students" / "mock"
DEFAULT_OUTPUT = STUDENT_DIR / "output" / "course_requests.json"
MAJOR_ELECTIVE = "تخصص اختياري"
MAJOR_REQUIRED = ("كلية إجباري", "تخصص إجباري")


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


def _with_partners(code, concurrent):
    """The course and every course that must be registered with it (a lecture and its lab)."""
    unit, stack = [], [code]
    while stack:
        current = stack.pop()
        if current not in unit:
            unit.append(current)
            stack.extend(concurrent.get(current, ()))
    return unit


def choose_courses(catalog, request, elective_counts):
    """Pick next term's courses: failed courses, then required ones, then electives.

    The term load comes from the planner's rules (first year, regular or final term).
    Required courses go in plan order: lower course level first, then the courses that
    open the most others. Electives go to the least chosen first, so students spread
    evenly over them; ``elective_counts`` carries that count from student to student.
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

    college_max = request.college_limits[1] if request.college_limits else request.max_credits
    chosen, hours, college_hours, elective_hours = [], 0, 0, 0
    for group, codes in (("retake", retakes), ("required", required), ("elective", electives)):
        for code in codes:
            measured = college_hours if request.college_target else hours
            if measured >= request.target_credits:
                break
            if group == "elective" and elective_hours >= electives_needed:
                break
            unit = [c for c in _with_partners(code, academic.concurrent) if c not in chosen]
            if not unit:
                continue
            added = sum(table.credits[c] for c in unit)
            added_college = sum(table.credits[c] for c in unit
                                if table.course_types.get(c, "college") == "college")
            if hours + added > request.max_credits or college_hours + added_college > college_max:
                continue
            chosen.extend(unit)
            hours += added
            college_hours += added_college
            for c in unit:
                if program[c]["category"] == MAJOR_ELECTIVE:
                    elective_hours += table.credits[c]
                    elective_counts[c] += 1
    return Choice(tuple(sorted(chosen)), hours, request.load_rule)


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
    """Choose every student's courses and group equal timetable course lists into requests."""
    elective_counts = Counter()
    choices = {}
    bundles = Counter()
    for name, record in students:
        request = parse_request(record)
        choice = choose_courses(catalog, request, elective_counts)
        timetable = tuple(c for c in choice.courses if c in catalog.timetable_courses)
        choices[name] = (record, request, choice, timetable)
        if timetable:
            bundles[timetable] += 1
    requests = [dict(id=f"students_{i:03d}", students=count, course_codes=list(codes))
                for i, (codes, count) in enumerate(sorted(bundles.items()), 1)]
    return requests, choices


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
          f"distinct course lists: {len(requests)}; course seats: {seats}.")
    print(f"Course requests: {args.output}\nEach student's courses: {table}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
