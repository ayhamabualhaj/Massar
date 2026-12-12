# Students mode, run 18: every section has a teacher (2026-12-12)

Changes since `../students_mode_two_phase/` (run 17):
- `teachers.csv` has a new column `wants_extra_hours` (1/0, the teacher's own choice; 0 = base
  load only). All 23 teachers are 1, so it changes nothing yet.
- Three labs that had one teacher were added to the teachers of their lecture:
  0612215 → د . خلدون المغربي (T13); 0612223 → علاء البطوش (T09) and د . تامر ابو خليل (T14);
  0615204 → د . سمية ابو صالح (T12). Reasons in `teatchers/faculty_course_choices.csv`.
- The search started from run 17's timetable (warm start worked).

| | Run 17 | Run 18 |
|---|---|---|
| Sections | 100 | 100 |
| Hard rule violations | 0 | 0 |
| Sections without a teacher | 4 | **0** |
| Students with their exact list | 819 / 891 | **821 / 891** |
| Full term after swaps | 891 / 891 | 891 / 891 |
| Students with 0 workable combinations | 59 | **55** |
| Median combinations per student | 23 | 22 |
| Section fill, all | 85.3% | 84.9% |
| Courses with several sections | 91.1% | 91.0% |
| Courses short of seats | 1 (0612342, 74/73) | 1 (0612342, 74/73) |

The labs now taught by the new teachers: 0612215 s1, s3, s4 (خلدون); 0612223 s1, s5, s7 (علاء).
0612321 (Mon/Wed 08:30) and 0612342 (Mon/Wed 14:30) do not clash.
Courses that stop the most students: 0612321 (19), 0613316 (19), 0612333 (13), 0614422 (9).

## Files

- `timetable.csv`: the timetable (the same as `college_optimizer/massar_v2_output/timetable.csv` on 2026-12-12);
  `by_major/`, `by_teacher/`: the same split per major and per teacher; `courses_not_offered.csv`.
- `result.json`: the full run result (sections, teachers, validation, fill); `run.log`: the console output.
- `input_snapshot.json`, `checksums.json`: the exact solver input of this run.
- `settings/`: `rules.csv`, `rooms.csv`, `courses.csv`, `teachers.csv`, `major_students.csv` and their README as used.
- `course_requests.json`, `course_choices.csv`: the demand built from the 891 students' lists.
- `timetable_check.csv`: per student: full / with swaps, dropped and added courses;
  `checked_university_timetable.csv`: the timetable as the student planner read it.
- `code_changes.patch`: every uncommitted code change at this point (`git diff -- '*.py'` against commit cc649b4).
  To rebuild: check out cc649b4, `git apply code_changes.patch`, copy `settings/` to `college_optimizer/settings/`, run `main.py`.
