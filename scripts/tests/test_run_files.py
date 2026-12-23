"""The run files start the right steps in the right order, and stop at a failure."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from massar_data.testing import copy_input, using_input
from scripts.college import run_college
from scripts.exam import run_exam


def run(module, argv, codes=()):
    """Run a file's main() without really starting its steps: the exit code and the steps."""
    codes = iter(codes)
    with (
        patch.object(module.subprocess, 'run') as start,
        contextlib.redirect_stdout(io.StringIO()),
        contextlib.redirect_stderr(io.StringIO()),
    ):
        start.side_effect = lambda *_, **__: unittest.mock.Mock(returncode=next(codes, 0))
        code = module.main(argv)
    commands = [call.args[0][1:] for call in start.call_args_list]
    for file, *_ in commands:
        assert Path(file).is_file(), file
    return code, [[Path(file).name, *options] for file, *options in commands]


class RunCollege(unittest.TestCase):
    def test_steps_of_each_demand_source(self):
        for source, first in (('students', [['demand.py']]), ('forecast', [])):
            with self.subTest(source=source), tempfile.TemporaryDirectory() as folder:

                def rules(name, body, source=source):
                    return dict(body, demand_source=source) if name == 'rules.json' else None

                with using_input(copy_input(Path(folder) / 'input', rules)):
                    code, steps = run(run_college, ['--replace-edited'])
                self.assertEqual(code, 0)
                self.assertEqual(
                    steps, [*first, ['college_timetable.py', '--replace-edited'], ['university_timetable.py']]
                )

    def test_stops_at_the_first_failure(self):
        code, steps = run(run_college, [], codes=[2])
        self.assertEqual((code, len(steps)), (2, 1))


class RunExam(unittest.TestCase):
    def test_confirms_the_courses_before_the_exams(self):
        # 3: some students cannot get their courses, which must not stop the exams.
        code, steps = run(run_exam, ['--profile', 'final', '--seconds', '5', '--new'], codes=[3, 0])
        self.assertEqual(code, 0)
        self.assertEqual(
            steps,
            [['confirmed_courses.py'], ['exam_plan.py', '--profile', 'final', '--seconds', '5.0', '--new']],
        )

    def test_stops_when_the_courses_cannot_be_confirmed(self):
        self.assertEqual(run(run_exam, ['--profile', 'final'], codes=[2]), (2, [['confirmed_courses.py']]))

    def test_exam_failure_is_reported(self):
        self.assertEqual(run(run_exam, ['--profile', 'final'], codes=[0, 3])[0], 3)

    def test_wrong_profile_starts_nothing(self):
        self.assertEqual(run(run_exam, ['--profile', 'nothing']), (2, []))


if __name__ == '__main__':
    unittest.main()
