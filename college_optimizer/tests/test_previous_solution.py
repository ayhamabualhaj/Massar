"""Which earlier timetable a new run starts from."""
import json
import tempfile
import unittest
from pathlib import Path

from college_optimizer.cli.main import _previous_solution


def _run(folder, name, valid=True, sha='old'):
    path = folder / 'runs' / name
    path.mkdir(parents=True)
    (path / 'result.json').write_text(json.dumps(dict(
        has_solution=valid, planned_sections=[{}] * 3, run_metadata=dict(input_sha256=sha),
        validation=dict(hard_rule_violations=0 if valid else 2))))


class PreviousSolutionTests(unittest.TestCase):
    def test_newest_valid_run_comes_first_even_if_unpublished_then_old_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            state, legacy = Path(tmp) / 'state', Path(tmp) / 'legacy'
            self.assertIsNone(_previous_solution(state, 'new'))
            _run(legacy, '20260101T000000Z')
            self.assertEqual(_previous_solution(state, 'new', legacy=legacy)['hint_only'], True)
            _run(state, '20260201T000000Z')
            _run(state, '20260301T000000Z', valid=False)
            hint = _previous_solution(state, 'old', legacy=legacy)
            self.assertNotIn('hint_only', hint)  # identical input: the newest valid run, used as is
            _run(state, '20260115T000000Z', sha='published')
            (state / 'PUBLISHED_RUN.txt').write_text('20260115T000000Z')
            # An older published run does not win over the newest valid run.
            self.assertEqual(_previous_solution(state, 'x')['run_metadata']['input_sha256'], 'old')
            self.assertEqual(_previous_solution(state, 'published', exact=True)['run_metadata']['input_sha256'],
                             'published')
            # An exact replay only accepts the published run with the same input.
            self.assertIsNone(_previous_solution(state, 'old', exact=True))


if __name__ == '__main__':
    unittest.main()
