# Reference scheduling run

This folder holds the run that produced the committed timetable (`massar_v2_output/timetable.csv`):
its result, input snapshot, major views and teacher views. `PUBLISHED_RUN.txt` names that run.
Real runs are stored privately (see the project [run instructions](../../README.md)), so a fresh
clone has none; tests then read this folder instead.

After publishing a timetable you intend to commit, refresh this folder from the same run:

```bash
../.venv/bin/python tools/refresh_reference_run.py
```

The tool copies nothing unless the published run's timetable equals the committed one.
The `archive/` folder contains older scenarios and test fixtures.
