# Course requirements

- `sources/`: nine photographed 2026 degree-plan pages for the five majors.

The degree plans the optimizers use moved to [`massar_input/data/programs.json`](../../../massar_input/README.md) on 2026-12-12 (the transcription's provenance fields, such as the source photo of each row, stayed in Git history under `five_majors_degree_plans.json`). Only the source photographs are kept here; the earlier transcriptions (`majors/`, the per-major CSVs, `five_majors_curriculum.json`) were removed on 2026-12-13 and remain in Git history. The code does not read this folder.

The structured records come from the project's earlier manual transcription, checked against the source photographs. They are not an official digital registration feed. Which courses are offered is in `massar_input/data/courses.json`.
