import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from streamlit.testing.v1 import AppTest
from ortools.sat.python import cp_model

from src.data_loader import load_j2_dataset
from src.solver.model import machine_ids, solve_jssp_instance
from src.solver.replanner import (
    replan_with_machine_breakdown,
    replan_with_rush_order,
    replan_with_supply_delay,
)


class MachineAndKpiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Deliberately sparse IDs. Both jobs can finish exactly on their due date.
        cls.instance = {"num_machines": 2, "jobs": [
            [{"machine": 2, "processing_time": 2}, {"machine": 2, "processing_time": 3}],
            [{"machine": 9, "processing_time": 2}],
        ]}
        cls.base = solve_jssp_instance(cls.instance)

    def test_actual_machine_ids(self):
        self.assertEqual(machine_ids(self.instance), [2, 9])
        self.assertEqual({t.machine for t in self.base.tasks}, {2, 9})
        for inst in load_j2_dataset()["instances"]:
            self.assertEqual(machine_ids(inst), list(range(1, inst["num_machines"] + 1)))

    def test_exact_makespan_including_rush_without_objective_pressure(self):
        self.assertEqual(self.base.makespan, max(t.end for t in self.base.tasks))
        for result in (
            replan_with_machine_breakdown(self.instance, self.base, 9, 90, 120, w_makespan=0),
            replan_with_supply_delay(self.instance, self.base, 0, 1, 0, 10, w_makespan=0),
            replan_with_rush_order(self.instance, self.base,
                                   [{"machine": 9, "processing_time": 8}],
                                   arrival_time=20, w_makespan=0),
        ):
            self.assertIn(result.status, ("FEASIBLE", "OPTIMAL"))
            end = max(t.end for t in result.new_tasks)
            self.assertEqual(result.new_makespan, end)
            self.assertEqual(result.makespan_delta, end - self.base.makespan)
            if result.disruption_summary["event_type"] == "rush_order":
                self.assertEqual(end, max(t.end for t in result.new_tasks if t.job_id == 2))

    def test_model_rejects_slack_before_optimization(self):
        # Probe feasibility, independently of whether the optimizer happens to
        # tighten the makespan. The old inequalities allowed this counterexample.
        original_solve = cp_model.CpSolver.solve

        def probe(solver, model):
            variables = {v.name: model.get_int_var_from_proto_index(i)
                         for i, v in enumerate(model.proto.variables)}
            ends = [v for name, v in variables.items() if name.startswith("end_j")]
            self.assertTrue(ends)
            for end in ends:
                model.add(variables["makespan"] > end)
            return original_solve(solver, model)

        with patch.object(cp_model.CpSolver, "solve", probe):
            cases = [
                solve_jssp_instance(self.instance),
                replan_with_machine_breakdown(self.instance, self.base, 9, 0, 3),
                replan_with_supply_delay(self.instance, self.base, 0, 1, 0, 3),
                replan_with_rush_order(self.instance, self.base,
                                       [{"machine": 9, "processing_time": 4}]),
            ]
        self.assertEqual([case.status for case in cases], ["INFEASIBLE"] * 4)

    def test_unknown_machine_rejected(self):
        for bad in (0, 1, 5, 10):
            with self.subTest(machine=bad):
                with self.assertRaisesRegex(ValueError, "Machine inexistante"):
                    replan_with_machine_breakdown(self.instance, self.base, bad, 0, 5)
                with self.assertRaisesRegex(ValueError, "Machine inexistante"):
                    replan_with_rush_order(self.instance, self.base, [
                        {"machine": 2, "processing_time": 2},
                        {"machine": bad, "processing_time": 1},
                    ])

    def test_last_machine_selectable_in_ui(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.enterContext(patch("src.audit.DB_PATH", Path(tmp) / "audit.sqlite3"))
        app = AppTest.from_file("../src/ui/app.py", default_timeout=60).run()
        app.selectbox[0].select(1).run()
        expected = [str(i) for i in range(1, 16)]
        self.assertEqual(app.selectbox(key="breakdown_machine_1").options, expected)
        app.selectbox(key="breakdown_machine_1").select(15).run()
        self.assertEqual(app.selectbox(key="breakdown_machine_1").value, 15)
        app.radio[0].set_value("Ordre Urgent (Rush Order)").run()
        for key in ("rush_m1_1", "rush_m2_1"):
            self.assertEqual(app.selectbox(key=key).options, expected)
            app.selectbox(key=key).select(15).run()
            self.assertEqual(app.selectbox(key=key).value, 15)
        self.assertFalse(app.exception)

    def check_delays(self, result, due_dates):
        self.assertIn(result.status, ("FEASIBLE", "OPTIMAL"))
        ends = [max(t.end for t in result.new_tasks if t.job_id == j)
                for j in range(len(due_dates))]
        late = [max(0, end - due) for end, due in zip(ends, due_dates)]
        self.assertEqual(result.disruption_summary["late_jobs"], sum(v > 0 for v in late))
        self.assertEqual(result.total_tardiness, sum(late))
        self.assertEqual(result.disruption_summary["total_tardiness"], sum(late))
        return late

    def test_breakdown_and_supply_share_rounded_dates(self):
        # round(5 * 1.25) = 6 and round(2 * 1.25) = 2.
        for result in (
            replan_with_machine_breakdown(self.instance, self.base, 9, 0, 3),
            replan_with_supply_delay(self.instance, self.base, 1, 1, 0, 3),
        ):
            self.assertEqual(self.check_delays(result, [6, 2]), [0, 3])
        custom = replan_with_machine_breakdown(self.instance, self.base, 9, 0, 2, slack_factor=2)
        self.assertEqual(self.check_delays(custom, [10, 4]), [0, 0])

    def test_rush_due_explicit_and_auto(self):
        for due, expected in ((None, 15), (14, 14), (11, 11)):
            with self.subTest(due=due):
                result = replan_with_rush_order(
                    self.instance, self.base, [{"machine": 9, "processing_time": 4}],
                    arrival_time=10, current_time=6, rush_due_date=due, w_tardiness=0,
                )
                self.assertEqual(result.disruption_summary["rush_due_date"], expected)
                self.assertEqual(self.check_delays(result, [6, 2, expected]),
                                 [0, 0, max(0, 14 - expected)])
                self.assertEqual(result.disruption_summary["rush_tardiness"], max(0, 14 - expected))
