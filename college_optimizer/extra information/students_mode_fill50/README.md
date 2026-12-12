# Students mode, run 3: run 2 + minimum_section_fill_percent 50 (2026-12-08)

The same as `../students_mode_clash_penalty/` (middle option + clash penalty), but with
`minimum_section_fill_percent` 50 instead of 20. It was run with the college `main.py`, so the
every-student check was run afterwards by hand (`python -m student_planner.check`).

| | Run 2 (fill 20) | Run 3 (fill 50) |
|---|---|---|
| Sections | 100 | 101 (lower bound 99) |
| Hard rule violations | 0 | 0 |
| Registrations dropped (clash) | 1 | 1 |
| Sections under half full | 19 | 14 (13 are the only section of a small course; 0612331 section 4 has 25 of 69) |
| Students with a full schedule | 824 / 891 | 824 / 891 |
| Students with no workable schedule | 67 | 67 |
| Search time | ~3610 s | ~3605 s |

Fill 50 gave fuller sections and the same student result. The seat shortfalls from
`registration_percent` 80 are still there (e.g. 0613101: 268 want it, 223 seats).
