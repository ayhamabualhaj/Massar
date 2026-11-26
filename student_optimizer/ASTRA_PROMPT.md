# Prompt for Astra

Copy everything below the line into Astra's session.

---

You are building **v1 of the Student Schedule Planner** for an IT college. The repository is at `/home/lime/PycharmProjects/Massar` and has two separate projects:

- `college_optimizer/`: **Masar**, the existing faculty timetabler (Python, OR-Tools CP-SAT). It decides sections, days, times, rooms and teachers, and publishes a validated timetable. **Treat it as read-only. Do not edit, import or refactor anything inside it.** If you think it needs a change (for example, a stable export file), write the proposal down and ask the project owner.
- `student_optimizer/`: **your project.** It is empty except for `PLAN.md` and this prompt.

## Read first

1. `student_optimizer/PLAN.md` is the agreed design and your specification. Follow it. Where it gives a v1 default for an open decision, use that default without asking.
2. Inspect the data contract described in PLAN.md before you design anything: the college's published `result.json` (`planned_sections`, `assignments` and their `meetings`), `course_requirements/five_majors_degree_plans.json`, `settings/teachers/teachers.csv`, `settings/rooms.csv`, `settings/operations.json` and `settings/course_types.json`. The published run is in the college optimizer's private state directory: `~/.local/state/masar/<checkout hash>/masar_v2_output/`, with `PUBLISHED_RUN.txt` naming the active `runs/<id>/`. Look there to find a real example, but make the path a configurable input in your code. Confirm, from the real data, how lectures and labs appear, how online sections are marked, and whether any course has more than one section. Several of the planner's choices depend on this.

## What to build (v1 only)

The student picks the courses. The planner picks one section per course and returns **up to three genuinely different** weekly schedules, ranked, each with a short Arabic explanation.

**Hard rules.** Never violate these:

- Include every required course. Never drop one silently.
- One valid section per course.
- No overlapping meetings.
- Travel time between consecutive in-person meetings in different buildings.
- Total credit hours within the configured limit (an input check with a clear message).

**Soft preferences.** These are weighted and never block a result. The student ranks their **top two** from:

- preferred days or days off, or fewest campus days
- earliest start and latest finish
- short gaps and a lunch break, or fewer back-to-back classes
- the week's shape: "lighter days" or "fewer campus days"
- spreading the courses the student marked as demanding across different days

Rank 1 must clearly outweigh rank 2.

**When no schedule exists,** name the smallest set of courses that conflict, in plain words. For example: "every section of the Networks lab overlaps your Databases lecture." Use assumption literals and `sufficient_assumptions_for_infeasibility()`.

**Every option reports** the preferences it could not meet and why, for example: "Monday appears because the only lab section for 0612317 meets on Monday."

**Diversity.** The options must differ in their campus-day sets or in at least two sections, not by one swapped section.

## Engineering requirements

- Python 3.11+, OR-Tools CP-SAT and `unittest`, using the repository virtual environment `../.venv`. Use only the standard library for CSV and JSON. Add no other dependencies without asking.
- A small package inside `student_optimizer/` with clearly separated modules for: loading the college export, the request format, the model, an **independent checker** that re-verifies every schedule against the hard rules without using the solver, explanations, and the CLI.
- CLI: `python -m <package> --run PATH --request request.json` writes `options.json` and prints an Arabic summary. Document the request format with one example in `student_optimizer/README.md`.
- Tests:
  - the hard rules, including a forced clash and a travel-time case
  - each soft preference changing the result when it is ranked first
  - an infeasible request naming the right conflicting courses
  - the diversity rule
  - a smoke test on the real published timetable
- Use readable code: short functions, docstrings, no lines over 100 characters. The college project's dense style is not a model to copy.
- Keep student requests private. Don't log them, and don't commit sample data containing real student information.
- Don't commit or push unless the project owner asks.

## How to work

1. Inspect the data. Then write a short note (10 lines at most) in your first reply covering: the data contract you found, anything in PLAN.md the real data contradicts, and your module layout. Then start building. Don't wait for approval unless the data contradicts the plan.
2. Build in this order: loader, checker, then the model with hard rules only, then the soft preferences, then the diversity rule, then explanations, then the CLI.
3. Ask the project owner only when you hit one of the open decisions in PLAN.md and its v1 default doesn't work, or when the college export lacks data you need.
4. Finish with a summary: what works, how to run it, the test results, and any v1 limitations (for example, seats aren't enforced).
