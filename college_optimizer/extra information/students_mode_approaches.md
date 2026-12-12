# Students mode: every approach tried so far (2026-12-06 to 2026-12-12)

"Accuracy" is how many of the 891 mock students can fit all their courses into one week with
the timetable (`student_planner.check`). A failed run has no timetable, so no accuracy.

| # | Date | Approach | Settings | Worked? | Sections | Accuracy (full schedule) | Folder |
|---|---|---|---|---|---|---|---|
| 1 | Dec 6 | **Forecast mode**: demand projected from major totals, not student records | old defaults | ✅ Yes | — | 839 / 891 (94.2%), 13 courses short of seats | `massar_v2_output/` |
| 2 | Dec 6 | **Exact course lists**: each student's own list kept clash-free (334 different lists) | route limit 4, T12 9 extra hours, 60 min | ✅ Yes (after 51 min) | 114 | **886 / 891 (99.4%)**, no course short of seats | `students_mode_trial/` |
| 3 | Dec 7 | Exact course lists after the random 9/12/15-hour draw (417 different lists) | fill 50, route 4, 30 min | ❌ No timetable found | — | — | — |
| 4 | Dec 7 | Same as 3 | fill 20, route 6, 30 min | ❌ No timetable found | — | — | — |
| 5 | Dec 7 | Same as 3 | fill 20, route 6, 60 min | ❌ No timetable found | — | — | — |
| 6 | Dec 7 | **Full search** (student by student) on all 891 | — | ❌ Out of memory (17 GB) in about 1 min | — | — | — |
| 7 | Dec 7 | **One or two majors at a time** (test only) | route 6, 15 min each | ✅ CYBER, AI, CS, SE, CIS, CS+SE · ❌ AI+CIS | CYBER 22, AI 42, CS 40 (minimum); SE 67, CIS 86, CS+SE 113 (about 2× the minimum) | not checked | `students_mode_major_tests/` |
| 8 | Dec 7 | **Percentage B**: 80% for every course, grouped by major and year, bundles up to 18 hours | route 6, 60 min | ❌ No timetable found (612 routes) | — | — | — |
| 9 | Dec 7 | **Middle option**: 80%; core courses of each major+year clash-free, every other course on its own | fill 20, route 4, 60 min | ✅ Yes | **99** (proven minimum) | 809 / 891 (90.8%), 17 courses short of seats | `students_mode_core_only/` |
| 10 | Dec 8 | **Middle option + clash penalty**: course pairs that share students kept apart as much as possible | same as 9 | ✅ Yes | 100 | **824 / 891 (92.5%)**, 17 courses short of seats | `students_mode_clash_penalty/` |
| 11 | Dec 8 | Same as 10 with `minimum_section_fill_percent` 50 | fill 50 | ✅ Yes | 101 | **824 / 891 (92.5%)**, 18 courses short of seats; average fill 77% | `students_mode_fill50/` |
| 12 | Dec 8 | Same as 11 + **room fit** (smallest free room after staffing) + `minimum_course_fill_percent` 30 | fill 75 | ✅ Yes | 100 | **830 / 891 (93.2%)**, 21 courses short of seats; fill 88.5% (95.1% for courses with several sections) | `students_mode_fill75/` |
| 13 | Dec 8 | First `room` column (mixed lecture/lab pools merged, 0612342 classroom), exact training counts | fill 75, 60 min of search | ❌ No timetable found | — | — | — |
| 14 | Dec 8 | `room` from the real schedule, no `both` (lectures classroom-only), 9 small courses closed | fill 50 | ✅ Yes | 87 | **745 / 891 (83.6%)**; fill 82.8% | `students_mode_real_rooms/` |
| 15 | Dec 10 | Demand floor at `registration_percent` 80 + 8 labs reopened + teacher stage keeps clash pairs apart | fill 50, 120 min | ❌ No timetable found | — | — | — |
| 16 | Dec 10 | Demand = the students' own lists (3525 seats), same fixes | fill 50, 120 min | ❌ No timetable found | — | — | — |
| 17 | Dec 11 | Same as 16 + **soft teacher limits + two-phase search** (teacher-free timetable first, then full search) | fill 50, 120 min | ✅ Yes | 100 | **819 / 891 (91.9%)**, 891/891 with swaps; fill 85.3%; 4 sections without a teacher | `students_mode_two_phase/` |
| 18 | Dec 12 | Same as 17 + `wants_extra_hours` column (all 1) + 3 labs added to their lecture's teachers | fill 50, 120 min, warm start from #17 | ✅ Yes | 100 | **821 / 891 (92.1%)**, 891/891 with swaps; fill 84.9%; every section has a teacher | `students_mode_lab_teachers/` |

## What it shows

- Runs 15 and 16 failed because the fill rule and the teacher limits together stop the search
  from finding a first timetable; #17 finds one without teachers first, then adds them (soft).

- The best accuracy (#2) came from exact course lists, but it stopped finishing once the random
  9/12/15-hour draw raised the number of different lists from 334 to 417 (#3 to #5).
- The full search (#6) is the most accurate method but does not fit in this machine's memory for 891 students.
- The middle option (#9 to #11) always finishes, with the fewest sections. It loses some accuracy
  because courses outside each group's core can clash.
- The clash penalty (#10) gave 15 more students a full schedule for 1 extra section.
- Fill 50 (#11) gave fuller sections and the same accuracy.
- Room fit (#12) raised the fill from 77% to 88.5% without opening sections or moving times; with fill 75 it also gave 6 more full schedules.

**Careful:** rows 1 and 2 were checked against the course choices from before the random-hours
draw, so they are not strictly comparable with rows 9 to 11.

## Earlier timetable (run #12): how full the sections are

`college_optimizer/massar_v2_output/timetable.csv` = `students_mode_fill75/timetable.csv`.
Settings: `minimum_section_fill_percent,75`, `minimum_course_fill_percent,30`, room fit on.
Fill over the college's rooms (98 sections): **88.5%** (3,208 students in 3,625 seats);
courses with several sections 95.1%, courses with one section 69.6%. The one-section courses
are below 90% because some are smaller than the smallest room (e.g. 5 students in the 13-seat lab).

Earlier, 0612331 section 4 (25 of 69 seats under fill 50) was not explained: its lecture-room
sections are their own pool of 25 students (`sections.py`, `section_pool`: course, delivery,
room type, weekly minutes), separate from the lab-room sections, so as the only section of that
pool it was exempt from the fill rule.

## Still open
- Core courses get 80% of their students, which is too few seats for first-year courses
  (e.g. 0613101: 268 want it, 223 seats). Idea: core courses at 100%.
- 38 students have no combination of courses that fits (three or more courses together; the
  pair penalty does not see that). Idea: lower `CORE_SHARE` so more courses are clash-free.
- The teacher stage re-times sections without the clash penalty, so it may undo some of the
  clash avoidance from #10. Not yet measured.
