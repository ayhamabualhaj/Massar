# Mock students (generated test data)

These 891 students are **not real**. A teammate generated them to look as close as possible to
the university's real students: names, student IDs, grades and records are all invented.

- `<cohort>_<major>_<number>.json`: one student, in the format the student planner reads:
  the major (`program_id`) and every course attempt so far (`previously_enrolled`, `passed` or
  `failed`). The generator's suggested schedules were left out: they were planned against an
  older timetable.
- `students_summary.csv`: one row per student (major, admission year, completed hours, GPA, ...)
  for reading and checking.

The college timetable can be built from these students (`demand_source,students` in
`college_optimizer/settings/rules.csv`).
