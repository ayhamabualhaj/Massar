# Student Schedule Planner — Plan

Combined plan from two design reviews (Claude Code and Opus 5.5), agreed with the project owner. Nothing here is built yet.

## The promise

> Choose the courses you need, tell us what a good week looks like, and we'll show you a few schedules you can actually attend.

The college optimizer (`../college_optimizer/`) decides the sections, days, times, rooms and teachers. The student planner never changes them. It only chooses among the sections that already exist.

## Scope

| Version | What it does |
|---|---|
| **v1** | The student picks the courses. The planner picks the sections. |
| **v2** | The planner can also suggest *which* courses to take this term (prerequisites, credit limits, graduation progress). |
| **v3** | Fair batch allocation of seats across all students, and a web interface. |

v1 is deliberately narrow: it gives "balanced week" a clear meaning and is useful on its own.

## Hard rules (every schedule shown must satisfy all of them)

1. Every course the student marks as required is included. **A course is never dropped silently.**
2. Exactly one valid section is chosen for each required course (lecture and lab are separate course codes; each needs its own section).
3. No two meetings overlap.
4. Enough travel time between consecutive in-person meetings in different buildings (`travel_minutes` from the college's `settings/operations.json`; online meetings need none).
5. Section capacity is respected **only when reliable enrollment data exists**. In v1 there is no live seat data, so capacity is shown as information, not enforced (see *Seats* below).
6. The total credit hours stay within the university limit (e.g. 12–18). In v1 this is an input check with a clear message, because the student chose the courses.

Prerequisites and "already passed" checks belong to v2, when the planner suggests courses.

### When no schedule exists

The planner names the conflict instead of returning "no result", for example:

> *Every available Networks lab overlaps your required Databases lecture.*

Implementation note: use CP-SAT assumption literals (one per required course or per pairwise conflict) and `sufficient_assumptions_for_infeasibility()` to find a small set of courses that cannot coexist, then explain that set in plain words. The student then decides what to change.

## Soft preferences (they shape the result but never block it)

If a student prefers Sun/Tue/Thu but a required lab only meets on Monday, they still get a valid schedule, and the explanation says exactly why Monday appears.

| Preference | Examples |
|---|---|
| Days | Prefer particular days; days off; fewest campus days |
| Times | Mornings or afternoons; no class before 09:00; finish by 14:00 |
| Gaps | Shorter gaps; a lunch break; fewer back-to-back classes |
| Demanding courses | Spread them across different days; keep certain days lighter |
| Teachers | Prefer or avoid a teacher (optional, later in v1) |

### Two meanings of "hardness"

1. **Shape of the week.** The student chooses between:
   - **Lighter days:** shorter longest day, more campus days.
   - **Fewer campus days:** compact, even if one day is long.
2. **Academic difficulty.** The student marks the courses *they* expect to find demanding, and the planner tries to put those on different days. Optionally, the department can give each course a default difficulty (1–5) that pre-fills these marks; the student can always change them.

### How the student ranks preferences

v1: the student picks and **ranks their top two preferences**. Rank decides the weight (the first preference clearly outweighs the second). v2 can add an "advanced" screen with Off/Low/Medium/High sliders for every preference.

## Output

Up to **three genuinely different** weekly timetables, each labelled by its character and explained in one or two sentences:

| Option | What the student sees |
|---|---|
| **Compact week** | "All five courses fit into three days. Tuesday has six hours of class, including both courses you marked as demanding." |
| **Lighter days** | "You come to campus four days. Your longest day is four hours, and your two demanding courses meet on different days." |

"Genuinely different" means different campus-day sets or at least two different sections, not the same week with one section swapped. Produce them by solving, adding a no-good cut (or a difference constraint) against previous answers, and solving again, optionally with the weights shifted toward each preference in turn.

Each option also reports which preferences it could not meet and why.

## Data from the college optimizer (read-only contract)

The student planner **does not import** the `masar` package and **never writes** into `college_optimizer/`. It reads exported files only:

| Need | Source |
|---|---|
| Sections, meetings (day, start, end), room, teacher | Published run's `result.json`: `planned_sections` (id, course_code, name_ar, section_number, students, delivery) joined with `assignments` (event_id, meetings, room_id, teacher_id). The active run id is in `PUBLISHED_RUN.txt` next to `runs/`. |
| Course names and credit hours | `college_optimizer/course_requirements/five_majors_degree_plans.json` |
| Teacher display names | `college_optimizer/settings/teachers/teachers.csv` |
| Rooms and buildings | `college_optimizer/settings/rooms.csv` (optional `building` column) |
| Travel times | `college_optimizer/settings/operations.json` → `travel_minutes` |
| Which courses are labs | `college_optimizer/settings/course_types.json` |

Days use the college convention: 1 = Monday … 7 = Sunday. Times are minutes from midnight.

The published run lives in the college optimizer's private state directory, whose path depends on the checkout. The planner therefore takes the run directory (or `result.json`) **as a configured path**, and refuses a run whose `validation.valid` is not true. A later improvement: the college optimizer exports a stable `student_sections.json` with exactly the fields above.

## Seats (important, unresolved)

The college optimizer plans sections from a forecast, so section sizes are planned, not live registrations. If many students use the planner separately, they will all be steered to the same "best" sections and overfill them. Options:

- (a) show live seat counts, so students compete as they do today;
- (b) a central batch mode: everyone submits preferences, and the system allocates all students at once, fairly;
- (c) planning only: ignore seats.

**v1 default: (c)**, with the planned section size shown. (b) is the long-term goal (v3).

## Technology

- Python 3.11+, Google OR-Tools CP-SAT (same versions as the college optimizer, same repository virtual environment `../.venv`), standard-library CSV/JSON, `unittest`.
- Each student problem is tiny (tens of sections), so a solve should take well under a second.
- An **independent checker**, separate from the solver, re-verifies every returned schedule against the hard rules, as the college optimizer does.
- v1 interface: a library function plus a CLI that reads a JSON request and writes JSON and a readable Arabic summary. A web page comes later.

## Open decisions for the project owner

| Question | v1 default until decided |
|---|---|
| Where does default course difficulty come from: department ratings, estimation from level/credits/lab, historical pass rates, or student ratings? | Student marks only; department ratings optional |
| How do students enter passed courses (v2): tick them on the degree plan, or import a transcript? | Not needed in v1 |
| Seats: live counts, central batch allocation, or planning only? | Planning only |
| Who uses it: students on a web page, or advisors? Arabic only or Arabic and English? | CLI; Arabic course names, messages in Arabic |
