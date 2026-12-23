# Pipeline

One command that runs the steps in the right order. From the top folder:

```bash
.venv/bin/python pipeline/main.py                          # publish the college and university timetables
.venv/bin/python pipeline/main.py --student 2004_AI_004    # ... then plan that student
.venv/bin/python pipeline/main.py --exams midterm          # ... then plan that exam profile
```

With `demand_source` set to `students` in `massar_data/input/rules.json`:

| Step | Folder | What it leaves in `massar_data/output/` |
|---|---|---|
| 1. Demand | `student_optimizer` | `student/course_requests.json` |
| 2. College timetable | `college_optimizer` | `college/timetable.csv` |
| 3. University timetable | `student_optimizer` | `university_timetable.csv` |
| 4. Confirmed courses | `student_optimizer` | `student/confirmed_courses.csv` |
| 5. One student, with `--student` | `student_optimizer` | `student/student_schedule.csv` |
| 6. Exams, with `--exams` | `exam_optimizer` | `exam/<profile>/` |

With `forecast`, step 1 is skipped, and step 4 runs only when the exams are asked for.

The pipeline only **starts** the steps. No data passes through it, and the steps never start each
other: each reads its files from `massar_data` and writes its result there. When a step fails, the
pipeline stops.

**When to use it:** after the students, study plans or courses change. **When not to:** to plan one
student or the exams again from the same timetable, run only that planner; the college step can
take up to `time_limit_minutes`.
