import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from langchain_core.messages import AIMessage
from streamlit.testing.v1 import AppTest

from src.data_loader import load_j2_dataset
from src.solver.model import ScheduledTask, ScheduleResult
from src.solver.replanner import (
    replan_with_machine_breakdown, replan_with_rush_order, replan_with_supply_delay,
)


INSTANCE = {
    "instance_id": "small", "num_jobs": 2, "num_machines": 2,
    "jobs": [
        [{"operation": 1, "machine": 0, "processing_time": 4},
         {"operation": 2, "machine": 1, "processing_time": 3},
         {"operation": 3, "machine": 0, "processing_time": 2}],
        [{"operation": 1, "machine": 1, "processing_time": 2},
         {"operation": 2, "machine": 1, "processing_time": 3}],
    ],
}
BASE = ScheduleResult("FEASIBLE", 10, [
    ScheduledTask(0, 1, 0, 0, 4, 4),
    ScheduledTask(0, 2, 1, 4, 7, 3),
    ScheduledTask(0, 3, 0, 7, 9, 2),
    ScheduledTask(1, 1, 1, 0, 2, 2),
    ScheduledTask(1, 2, 1, 7, 10, 3),
])


class SupplyTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.enterContext(patch("src.audit.DB_PATH", Path(tmp) / "audit.sqlite3"))

    def check_schedule(self, result):
        self.assertIn(result.status, ("OPTIMAL", "FEASIBLE"))
        tasks = result.new_tasks
        self.assertEqual(result.new_makespan, max(t.end for t in tasks))
        for a in tasks:
            for b in tasks:
                if a.job_id == b.job_id and a.operation < b.operation:
                    self.assertLessEqual(a.end, b.start)
                if a is not b and a.machine == b.machine:
                    self.assertTrue(a.end <= b.start or b.end <= a.start)

    def test_supply(self):
        result = replan_with_supply_delay(INSTANCE, BASE, 0, 2, 3, 12)
        self.check_schedule(result)
        tasks = {(t.job_id, t.operation): t for t in result.new_tasks}
        self.assertEqual(len(tasks), 5)
        for old in BASE.tasks:
            task = tasks[old.job_id, old.operation]
            if old.start < 3:
                self.assertEqual(old, task)
            else:
                self.assertGreaterEqual(task.start, 3)
        self.assertGreaterEqual(tasks[0, 2].start, 15)
        self.assertLessEqual(tasks[1, 2].end, 15)
        self.assertEqual(result.total_tardiness, 9)
        self.assertEqual(result.disruption_summary["late_jobs"], 1)

    def test_boundary_and_started(self):
        for now in (4, 5, 7):
            r = replan_with_supply_delay(INSTANCE, BASE, 0, 2, now, 20)
            self.check_schedule(r)
            self.assertEqual(r.disruption_summary["new_start"], 24 if now == 4 else 4)

    def test_invalid(self):
        for args in [(-1, 1, 0, 1), (2, 1, 0, 1), (1, 3, 0, 1),
                     (0, 1, -1, 1), (0, 1, 0, 0), (0, 1, 0, -1), (0, 1, 0, 1.5)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                replan_with_supply_delay(INSTANCE, BASE, *args)
        with self.assertRaises(ValueError):
            replan_with_supply_delay(INSTANCE, ScheduleResult("UNKNOWN", -1, []), 0, 1, 0, 2)

    def test_breakdown(self):
        r = replan_with_machine_breakdown(INSTANCE, BASE, 1, 4, 15)
        self.check_schedule(r)
        self.assertEqual(len(r.new_tasks), 5)
        self.assertTrue(all(t.machine != 1 or t.end <= 4 or t.start >= 15 for t in r.new_tasks))

    def test_rush(self):
        r = replan_with_rush_order(INSTANCE, BASE, INSTANCE["jobs"][1], arrival_time=5)
        self.check_schedule(r)
        self.assertEqual(len(r.new_tasks), 7)
        self.assertTrue(all(t.start >= 5 for t in r.new_tasks if t.job_id == 2))

    def test_arbitration_profiles(self):
        app = AppTest.from_file("../src/ui/app.py", default_timeout=30).run()
        self.assertNotIn("Fonction Objectif (Poids)", [h.value for h in app.subheader])
        self.assertEqual(len([s for s in app.slider if s.label.startswith("Poids")]), 3)
        profiles = {
            "Équilibré": (1.0, 1.0, 0.2),
            "Makespan prioritaire": (3.0, 0.5, 0.2),
            "Ponctualité prioritaire": (0.5, 3.0, 0.2),
            "Stabilité prioritaire": (0.5, 0.5, 2.0),
        }
        keys = ("w_makespan", "w_tardiness", "w_nervousness")
        for profile, expected in profiles.items():
            app.selectbox(key="arbitration_profile").select(profile).run()
            self.assertFalse(app.exception)
            self.assertEqual(tuple(app.slider(key=k).value for k in keys), expected)
        app.slider(key="w_nervousness").set_value(1.4).run()
        app.run()
        self.assertEqual(app.slider(key="w_nervousness").value, 1.4)
        app.selectbox(key="arbitration_profile").select("Équilibré").run()
        self.assertEqual(tuple(app.slider(key=k).value for k in keys), profiles["Équilibré"])

    @patch("src.agent.graph.explain_replan", return_value="Test")
    @patch("src.data_loader.load_j2_dataset", return_value={"instances": [INSTANCE]})
    def test_solver_weights_all_scenarios(self, _loader, _explain):
        app = AppTest.from_file("../src/ui/app.py", default_timeout=30).run()
        app.selectbox(key="arbitration_profile").select("Ponctualité prioritaire").run()
        expected = {"w_makespan": 0.5, "w_tardiness": 3.0, "w_nervousness": 0.2}
        app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state["sim_data"]["replan"].objective_weights, expected)
        manual = {"w_makespan": 1.7, "w_tardiness": 2.3, "w_nervousness": 0.8}
        for key, value in manual.items():
            app.slider(key=key).set_value(value).run()
        for label in app.radio[0].options:
            with self.subTest(scenario=label):
                app.radio[0].set_value(label).run()
                if label == "Rupture de matière première":
                    app.selectbox(key="supply_0_job").select(0).run()
                    app.selectbox(key="supply_0_op_0").select(1).run()
                app.sidebar.button[0].click().run()
                self.assertFalse(app.exception)
                result = app.session_state["sim_data"]["replan"]
                self.assertIn(result.status, ("OPTIMAL", "FEASIBLE"))
                for key, value in manual.items():
                    self.assertAlmostEqual(result.objective_weights[key], value)

    def test_supply_time_inputs(self):
        app = AppTest.from_file("../src/ui/app.py", default_timeout=30).run()
        app.radio[0].set_value("Rupture de matière première").run()

        def check_times(start, duration):
            self.assertFalse(app.exception)
            self.assertEqual([n.value for n in app.number_input], [start, duration])
            for field in app.number_input:
                self.assertIs(type(field.value), int)
                self.assertFalse(field.disabled)
                self.assertEqual(field.step, 1)
            self.assertIn(f"Réapprovisionnement à {start + duration} min",
                          [message.value for message in app.info])

        check_times(0, 20)
        app.selectbox[0].select(1).run()  # TA02_disrupted
        check_times(22, 21)
        app.number_input[0].set_value(30).run()
        check_times(30, 21)
        app.number_input[1].set_value(50).run()
        check_times(30, 50)
        app.run()
        check_times(30, 50)
        app.selectbox[0].select(0).run()
        check_times(0, 20)
        app.selectbox[0].select(1).run()
        check_times(30, 50)

    @patch("src.agent.explainer.get_llm")
    def test_ui_and_agent(self, llm):
        event = next(d for i in load_j2_dataset()["instances"]
                     for d in i["disruptions"] if d["type"] == "supply_delay")
        data = {"instances": [INSTANCE, dict(INSTANCE, instance_id="small2", disruptions=[event])]}
        invoke = llm.return_value.bind_tools.return_value.invoke
        invoke.return_value = AIMessage(content="Bilan de test")
        with patch("src.data_loader.load_j2_dataset", return_value=data):
            app = AppTest.from_file("../src/ui/app.py", default_timeout=30).run()
            app.radio[0].set_value("Rupture de matière première").run()
            self.assertEqual([n.value for n in app.number_input], [0, 20])
            app.button[0].click().run()
            invoke.assert_not_called()
            app.selectbox[0].select(1).run()
            self.assertEqual([n.value for n in app.number_input], [event["start_time"], event["duration"]])
            app.selectbox[2].select(0).run()
            app.selectbox[3].select(1)
            app.number_input[0].set_value(0)
            app.button[0].click().run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.metric), 8)
            self.assertEqual(len(app.get("plotly_chart")), 2)
            self.assertTrue(app.dataframe)
            prompt = invoke.call_args.args[0][1].content
            self.assertIn('"event_type": "supply_delay"', prompt)
            self.assertIn(f'"restock_time": {event["duration"]}', prompt)
            self.assertIn('"changed_job_operations"', prompt)
            report = app.session_state["sim_data"]["explanation"]
            self.assertIn(f"Réapprovisionnement à {event['duration']} min", report)
            self.assertNotIn("Bilan de test", report)
