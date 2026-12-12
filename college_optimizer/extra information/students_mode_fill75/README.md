# Students mode, run 4: room fit + fill 75 + course fill 30 (2026-12-08)

The same as `../students_mode_fill50/`, with three changes:
- every section moves to the smallest free room that fits it once times and teachers are final
  (`massar/scheduling/room_fit.py`; times, teachers and students stay the same);
- `minimum_section_fill_percent` 75 instead of 50;
- `minimum_course_fill_percent` 30 (closes a course under 30% of its smallest room; closed none).

Run with the root `main.py`, so the every-student check ran too.

| | Run 3 (fill 50) | Run 4 (room fit, fill 75) |
|---|---|---|
| Sections | 101 | 100 (lower bound 99) |
| Hard rule violations | 0 | 0 |
| Registrations dropped (clash) | 1 | 2 |
| Section fill, all | 76.6% | **88.5%** (3,208 students in 3,625 seats) |
| Section fill, courses with several sections | 90.9% | **95.1%** |
| Section fill, courses with one section | 46.2% | 69.6% |
| Students with a full schedule | 824 / 891 | **830 / 891** |
| Students with no workable schedule | 67 | 61 |
| Search time | ~3605 s | ~3633 s |

Room fit moved 48 sections (4,058 -> 3,625 seats). Fill is counted over the college's own
rooms (98 sections with a room). The seat shortfalls from `registration_percent` 80 are still
there (e.g. 0613101: 268 want it, 223 seats).
