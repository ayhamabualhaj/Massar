# Students mode, run 1: middle option (2026-12-07)

The first students-mode run that found a timetable for all 891 mock students.

## How the demand was built
- Students are grouped by major and study year (`study_year = completed_hours // 33 + 1`, at most 4).
- `registration_percent` = 80: each course gets 80% of the students who could take it, rounded to a step of 5 (at least 5).
- **Core courses** (wanted by at least 50% of a group) become nested bundles per group, at most 18 hours each. Students in a bundle get these courses without clashes.
- **Every other course** is its own request (a lecture and its lab together). These courses may clash with each other.
- 83 requests, 3330 course seats.

## Settings
time_limit 120 min, minimum_section_fill_percent 20, solver_route_limit 4, students_may_miss_courses 1, sections_may_have_no_teacher 1, T12 max_extra_hours 9. Compact search, about 3600 s.

## Result
| | |
|---|---|
| Sections | **99** (equal to the lower bound, minimum proven) |
| Hard rule violations | 0 |
| Registrations dropped (clash) | 2 |
| Sections without a teacher | 0 |
| Students with a full schedule | **809 / 891** |
| Students with no workable schedule | 82 |

Courses that stop the most students: 0612333 (23), 0615205 (15), 0615454 (12), 0613102 (12).

Too few seats for some first-year courses, because 80% is too low for courses almost everyone takes. For example, 0613101 has 268 wanting it and 223 seats, and 0612112 has 215 wanting it and 180 seats.

Run 2, with clashes kept low, is in `../students_mode_clash_penalty/`.
