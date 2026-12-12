# Students mode, run 2: middle option + clash penalty (2026-12-08)

Same demand and settings as run 1 (`../students_mode_core_only/`), plus one change. Pairs of non-core courses that many students take together are kept from overlapping **as much as possible, not forbidden**.

## What the clash penalty does
- `student_planner/demand.py` counts, from each student's own course list, the pairs of courses taken together that are not already in the same request. It keeps the heaviest 300 pairs with at least 5 students; this run had 237 pairs, the largest with 97 students. They are written as `avoid_clash_with` in `course_requests.json`.
- `massar/scheduling/slot_planning.py` (`_course_clashes`) adds a cost for each overlapping time slot of such a pair, equal to the number of shared students.
- Sections cost 100 each, so one extra section is worth avoiding a clash with up to about 100 student-slots. Missed registrations still cost more than everything else.

## Result compared with run 1
| | Run 1 (no penalty) | Run 2 (penalty) |
|---|---|---|
| Sections | 99 (minimum proven) | 100 (lower bound 99) |
| Hard rule violations | 0 | 0 |
| Registrations dropped (clash) | 2 | 1 |
| Students with a full schedule | 809 | **824** |
| Students with no workable schedule | 82 | **67** |
| Search time | ~3600 s | ~3610 s |

Run 2 started from run 1's 99 sections as a hint.

Courses that stop the most students in run 2: 0612333 (15, down from 23), 0614422 (11), 0615206 (10), 0613453 (8). The run 1 leaders 0615205, 0615454 and 0613102 dropped out or fell.

The seat shortfalls remain, because they come from `registration_percent` 80 and not from clashes. For example, 0613101 has 268 wanting it and 221 seats; 0612112 has 215 and 187; 0612223 has 219 and 180. The every-student check does not count seats; it only looks at times. So the seat shortfalls are a separate problem, and the 67 are not caused by them.

## Why the 67 students still have no schedule
| Reason (from timetable_check.csv) | Run 1 | Run 2 |
|---|---|---|
| No combination of the offered courses fits the 9–18 hour range with times and travel | 35 | 38 |
| Every section of course A overlaps every section of course B (a direct pair clash) | ~37 | ~19 |
| A course they need has no section this term | 7 | 7 |
| Offered courses add up to fewer than 9 hours | 3 | 3 |

The penalty roughly halved the direct pair clashes, for example Data Science Fundamentals vs Data Engineering (11 → 0). The "no combination fits" group (three or more courses together) did not shrink, because the penalty only looks at pairs.
