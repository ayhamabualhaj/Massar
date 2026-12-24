"""limits.json: defaults, wrong values, and each solver obeying its limits."""

import tempfile
import unittest
from unittest.mock import patch

from ortools.sat.python import cp_model

from college_optimizer.core.shared.budget import configure_search, run_budget
from exam_optimizer.core.solver import NoSchedule
from exam_optimizer.core.solver import solve as solve_exams
from exam_optimizer.models.exams import Exam, Room, Slot
from massar_data import InputError, load_input, load_limits, usable_cores
from massar_data.testing import using_input, write_input, write_limits
from student_optimizer.core.solver import search_limits
from student_optimizer.core.solver import solve as solve_student

COURSE = dict(code='0612102', name='Math', credit_hours=3)


def used_parameters(run):
    """The parameters of the solver that ``run`` starts."""
    seen, original = [], cp_model.CpSolver.solve

    def record(solver, *args):
        seen.append((solver.parameters.num_workers, solver.parameters.max_time_in_seconds))
        return original(solver, *args)

    with patch.object(cp_model.CpSolver, 'solve', record):
        run()
    return seen


class LimitsFileTests(unittest.TestCase):
    def test_missing_limits_take_their_defaults(self):
        with tempfile.TemporaryDirectory() as folder, using_input(folder):
            limits = load_limits()
            self.assertEqual((limits.college.cores, limits.exam.cores, limits.student.cores), (8, 8, 1))
            write_limits(folder, exam=dict(cores=2))
            limits = load_limits()
            self.assertEqual((limits.exam.cores, limits.exam.ram_mb), (2, 4096))
            self.assertEqual(limits.college.cores, 8)

    def test_wrong_limits_are_refused(self):
        with tempfile.TemporaryDirectory() as folder, using_input(folder):
            for wrong in (
                dict(cores=0),
                dict(cores='4'),
                dict(ram_mb=10),
                dict(core=4),
                dict(time_limit_minutes=-1),
                dict(time_limit_minutes=float('nan')),
            ):
                with self.subTest(wrong=wrong):
                    write_limits(folder, exam=wrong)
                    with self.assertRaisesRegex(InputError, next(iter(wrong))):
                        load_limits()

    def test_changing_a_limit_keeps_the_fingerprint(self):
        with tempfile.TemporaryDirectory() as folder, using_input(write_input(folder, courses=[COURSE])):
            before = load_input().fingerprint
            write_limits(folder, college=dict(cores=2))
            with using_input(folder):
                self.assertEqual(load_input().fingerprint, before)

    def test_no_more_cores_than_the_computer_has(self):
        with patch('massar_data.adapters.loader.os.cpu_count', return_value=4):
            self.assertEqual((usable_cores(16), usable_cores(2)), (4, 2))


class SolverTests(unittest.TestCase):
    def test_college_caps_every_search(self):
        solver = cp_model.CpSolver()
        solver.parameters.num_workers = 4
        with run_budget(60, cores=2):
            configure_search(solver)
        self.assertEqual(solver.parameters.num_workers, 2)

    def _exam(self, **limits):
        from datetime import date

        slot = Slot(0, date(2026, 11, 15), 540, 600)
        return solve_exams(
            [Exam('A', 'a', 1)], [slot], {'s': ('A',)}, {0: [Room('R', 'r', 40)]}, max_per_day=1, **limits
        )

    def test_exam_limits_reach_the_solver(self):
        self.assertEqual(used_parameters(lambda: self._exam(seconds=7, cores=3, ram_mb=10**6)), [(3, 7)])

    def test_exam_says_when_ram_ran_out(self):
        with patch('exam_optimizer.core.solver.solve_within', return_value=(cp_model.UNKNOWN, True)):
            with self.assertRaisesRegex(NoSchedule, 'RAM limit'):
                self._exam(ram_mb=512)

    def test_student_limits_reach_the_solver(self):
        def run():
            with search_limits(2, 10**6, 5):
                solve_student(cp_model.CpModel())

        ((cores, seconds),) = used_parameters(run)
        self.assertEqual(cores, 2)
        self.assertAlmostEqual(seconds, 5, delta=0.5)

    def test_student_says_when_ram_ran_out(self):
        with patch('student_optimizer.core.solver.solve_within', return_value=(cp_model.UNKNOWN, True)):
            with search_limits(1, 512, 5), self.assertRaisesRegex(RuntimeError, 'ram_mb'):
                solve_student(cp_model.CpModel())

    def test_the_ram_guard_stops_a_running_search(self):
        from massar_data.core.search import solve_within

        # A pigeonhole problem: far too hard to finish in the time a stopped search takes.
        model = cp_model.CpModel()
        at = [[model.new_bool_var('') for _ in range(13)] for _ in range(14)]
        for row in at:
            model.add_bool_or(row)
        for hole in range(13):
            for i in range(14):
                for j in range(i):
                    model.add_bool_or([at[i][hole].Not(), at[j][hole].Not()])
        solver = cp_model.CpSolver()
        solver.parameters.num_workers = 1
        solver.parameters.max_time_in_seconds = 20
        solver.parameters.cp_model_presolve = False
        with patch('massar_data.core.search.memory_mb', return_value=600):
            status, stopped = solve_within(solver, model, 512)
        self.assertTrue(stopped)
        self.assertEqual(status, cp_model.UNKNOWN)
        self.assertLess(solver.wall_time, 5)


if __name__ == '__main__':
    unittest.main()
