# Tests: students mode, one major at a time and in pairs (not published)

Run on 2026-12-07 to find out why `demand_source,students` finds no timetable for all 891
mock students. None of these timetables is the active one; each test had its own output folder.

Settings for every test: `minimum_section_fill_percent,20`, `solver_route_limit` 6 (in
`data/forecast.json`), the real `settings/teachers.csv`, all rooms. Each test ran
`main.py --requests <its course_requests.json> --seconds 900`. CS had `--seconds 1800`.

| Test | Students | Distinct course lists | Search | Result | Sections | Minimum possible |
|---|---|---|---|---|---|---|
| CYBER | 83 | 31 | full | best possible (3 s) | 22 | 22 |
| AI | 194 | 88 | full | best possible | 42 | 42 |
| CS | 202 | 96 | full | best possible (31 s of search) | 40 | 40 |
| SE | 205 | 118 | compact | found, all 9 min of search | 67 | 39 |
| CIS | 207 | 116 | compact | found, all 9 min of search | 86 | 41 |
| CS+SE | 407 | 211 | compact | found, all 9 min of search | 113 | 61 |
| AI+CIS | 401 | 200 | compact | **none found in 15 min** | — | 63 |
| All five majors | 891 | 417 | compact | **none found** in 30 or 60 min of search | — | 105 |

The test series was stopped before CIS+CYBER, CS+SE+CIS, AI+CIS+CYBER and CS+SE+CIS+AI.

"Minimum possible" is the count from room sizes alone (`required_sections_lower_bound`); time
clashes can make the real minimum higher.

## What it shows

- The full search (student by student, used up to 200 students) reached the minimum every time.
- The compact search (`massar/scheduling/slot_planning.py`, used above 200 students) opens about
  twice the sections needed, and from about 400 students on it finds nothing.
- The student records and rules are not the problem: each major alone gets a timetable.
- What makes it hard is the number of distinct course lists. Every list must fit in one week
  without a clash.

## Files in each folder

| File | What it is |
|---|---|
| `course_choices.csv` | each student's chosen courses |
| `course_requests.json` | those choices grouped into the demand given to the solver |
| `run.log` | what the solver printed |
| `timetable.csv` | the timetable, when one was found |
