# Students mode, run 17: two-phase search, exact lists, 8 labs reopened (2026-12-11)

Changes since `../students_mode_real_rooms/` (run 14):
- **Demand = the students' own lists.** Each course gets exactly the students whose chosen list
  holds it (`student_planner/demand.py`); `registration_percent` is no longer used. 3525 seats.
- **8 lab courses reopened.** `courses.csv` `room` set to `lab` for 0612318, 0612412, 0612413,
  0614448, 0615207, 0615344, 0615434, 0615454 (they were `classroom` and had no room to go to).
- **Teacher limits are soft** when `sections_may_have_no_teacher` is 1: going over a teacher's
  hours or teaching two sections at once is allowed, but costs more than any section or clash.
- **Two-phase search** (`slot_planning.py`): first find any timetable without teachers (up to 25%
  of the time, at most 20 min), then use it as the starting point for the full search. Runs 15
  and 16 found nothing in 2 hours without this; with it a timetable is found in about 15 min.
- **Teacher stage keeps clash pairs apart** (`fixed.py`): sections of course pairs that share
  students stay apart when re-timed; it retries without this if that has no solution.
- **Swap check** (`student_planner/check.py`): a student without a full schedule drops the course
  that blocks them and takes another eligible one.

| | Run 14 (real rooms) | Run 17 (two-phase) |
|---|---|---|
| Sections | 87 | 100 |
| Hard rule violations | 0 | 0 |
| Sections without a teacher | 0 | **4** (see below) |
| Section fill, all | 82.8% | **85.3%** |
| Courses with several sections | 87.9% | 91.1% |
| Courses with one section | 68.4% | 69.6% |
| Students with their exact list | 745 / 891 | **819 / 891** |
| Full term after swaps | 891 / 891 | 891 / 891 |
| Students with 0 workable combinations | 140 | **59** |
| Median combinations per student | 18 | **23** |
| Courses short of seats | several | 1 (0612342: 74 want, 73 seats) |
| 0612321 / 0612342 clash | Mon/Wed 11:30 both | apart (Sun/Tue/Thu vs Mon/Wed) |

## Sections without a teacher

0612215 s1, 0612223 s1 and s7, 0615204 s2: one-hour Thursday labs. `teachers.csv` lists one
teacher per lab: عاهد السبوع for 0612215, فاطمة الشراري for 0612223 and 0615204. Thursday has 7
one-hour slots; فاطمة's labs need at least 8 (9 sections here), so at least one stays without a
teacher whatever the timing. Fixing it needs a second qualified teacher for 0612223/0615204
(qualifications come from one past semester). With better timing 2 of the 4 could get a teacher
(عاهد has a free hour; فاطمة has 13:30 free).

Courses that stop the most students: 0612332 (16), 0612317 (15), 0614422 (11), 0612333 (10),
0612321 (10). Courses dropped most in swaps: 0612332 (17), 0614422 (6).
