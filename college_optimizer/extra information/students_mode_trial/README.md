# Trial: a timetable built from student records (not published)

A one-off trial of `demand_source,students`, run on 2026-12-06. **It is not the active
timetable** and was built with one setting your real `settings/` does not have:

- **T12 may teach 9 extra hours instead of 6.** With the real `teachers.csv` no timetable is
  possible in students mode: T12 is the only teacher of Theory of Computation (`0612201`),
  which the records give 88 students (3 sections), and with T12's other courses that nobody
  else teaches this needs at least 20 hours a week against a limit of 18.
- **The students are the 891 mock students** in `student_optimizer/students/mock/` (generated
  test data, not real records).

The solver found the timetable after about 51 of its 60 minutes: 114 sections, checked valid.

| File | What it is |
|---|---|
| `timetable.csv` | the timetable |
| `by_major/`, `by_teacher/` | the same timetable per major and per teacher |
| `result.json` | the full solver result |
| `course_choices.csv` | each student's chosen courses for the term |
| `course_requests.json` | those choices grouped into the demand given to the solver |
| `timetable_check.csv` | every student checked against this timetable |

Checked against every student, compared with the forecast timetable:

| | Forecast timetable | This timetable |
|---|---|---|
| Students who get their full course list | 839 of 891 | 886 of 891 |
| Students with no workable schedule | 52 | 5 |
| Courses with fewer seats than students | 13 | none |
