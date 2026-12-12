# Students mode, run 5: rooms from the real schedule (2026-12-08)

Changes since `../students_mode_fill75/`:
- `courses.csv` `room` column: labs (and courses held only in labs in the real schedule) `lab`,
  every other timed course `classroom` (no `both`), 6 courses `online`, projects/training `no_room`;
- fill back to 50 (run 4b with fill 75 and the first room setup found no timetable in 60 min);
- field training at exact counts, small courses never rounded to 0, 9 small classroom courses
  closed by `minimum_course_fill_percent` 30 (see `courses_not_offered.csv`);
- the search got 72 of 120 minutes (the hint/time-split fixes); it still started from scratch
  because the demand changed.

| | Run 4 (fill75) | Run 5 (real rooms, fill 50) |
|---|---|---|
| Sections | 100 | 87 |
| Hard rule violations | 0 | 0 |
| Registrations dropped (clash) | 2 | 0 |
| Section fill, all | 88.5% | 82.8% |
| Courses with several sections | 95.1% | 87.9% |
| Courses with one section | 69.6% | 68.4% |
| Students with a full schedule | 830 / 891 | **745 / 891** |
| Students with no workable schedule | 61 | 146 |

Courses that stop the most students: 0612342 (35), 0612321 (33), and the closed courses
0614448 (21), 0612318 (15), 0615207 (14), 0615344 (13), 0612412 (9), 0615454 (8), 0615434 (7).
