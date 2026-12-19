# Reference scheduling run

This folder holds the run that produced the committed timetable
(`massar_data/output/college/timetable.csv`): a copy of that timetable, its result, input
snapshot, major views and teacher views. `PUBLISHED_RUN.txt` names that run.
Real runs are stored privately (see the project [run instructions](../../README.md)), so a fresh
clone has none; tests then read this folder instead. The student planner's tests build their
university timetable from `timetable.csv` here, so they do not change when a new run is published.

After publishing a timetable you intend to commit, refresh this folder from the same run:

```bash
../.venv/bin/python -m college_optimizer.cli.refresh_reference
```

The tool copies nothing unless the published run's timetable equals the committed one.
The `archive/` folder contains older scenarios and test fixtures.
