# Mock students (generated test data)

The 891 mock students now live in [`massar_input/data/students.json`](../../../massar_input/data/students.json), the
file the university database will fill later. Until it does, that file holds these **invented**
students: a teammate generated them to look as close as possible to the university's real
students, but names, student IDs, grades and records are all made up.

- `students_summary.csv`: one row per mock student (major, admission year, completed hours,
  GPA, ...) for reading and checking.

The college timetable can be built from the students in `massar_input/data/` (`demand_source,students` in
`college_optimizer/settings/rules.csv`).
