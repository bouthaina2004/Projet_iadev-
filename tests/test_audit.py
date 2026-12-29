import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from langchain_core.messages import AIMessage
from streamlit.testing.v1 import AppTest

from src.audit import AuditLog, REASONS
from src.agent.explainer import explain_replan
from src.agent.tools import build_scheduling_tools, invoke_scheduling_tool
from src.solver.model import solve_jssp_instance
from src.solver.replanner import replan_with_machine_breakdown, replan_with_supply_delay


INSTANCE = {
    "instance_id": "audit_test", "num_jobs": 1, "num_machines": 2,
    "jobs": [[{"machine": 1, "processing_time": 4}, {"machine": 2, "processing_time": 3}]],
    "disruptions": [{"machine_id": 1, "start_time": 1, "duration": 5}],
}


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "data" / "audit.sqlite3"
        self.enterContext(patch("src.audit.DB_PATH", self.path))
        self.log = AuditLog()

    def start(self, status="FEASIBLE"):
        sid = self.log.start("audit_test", "Panne Machine", {
            "w_makespan": 1.2, "machine_id": 1, "prompt": "private", "api_key": "private",
        })
        self.log.record(sid, "Solveur", status, {"makespan": 12})
        return sid

    def test_persistence_and_filters(self):
        self.assertTrue(self.path.is_file())
        sid = self.start()
        other = self.start()
        self.assertNotEqual(sid, other)
        reopened = AuditLog(self.path)
        self.assertEqual(len(reopened.history()), 4)
        events = reopened.history(sid, "Simulation")
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0]["utc"].endswith("+00:00"))
        self.assertEqual(json.loads(events[0]["details"]), {"w_makespan": 1.2, "machine_id": 1})

    def test_single_decision_per_simulation(self):
        a, b = self.start(), self.start("OPTIMAL")
        self.log.decide(a, "Accepté")
        self.assertIsNone(self.log.decision(b))
        self.log.decide(b, "Refusé", REASONS[0])
        with self.assertRaises(ValueError):
            AuditLog().decide(a, "Refusé")
        self.assertEqual(AuditLog().decision(a), "Accepté")
        self.assertEqual(AuditLog().decision(b), "Refusé")
        self.assertIn(REASONS[0], self.log.history(b, "Décision")[0]["details"])

    def test_no_acceptance_without_solution(self):
        for status in ("INFEASIBLE", "MODEL_INVALID", "UNKNOWN", "Erreur"):
            with self.subTest(status=status), self.assertRaises(ValueError):
                self.log.decide(self.start(status), "Accepté")
        with self.assertRaises(ValueError):
            self.log.decide("missing", "Accepté")
        self.assertEqual(self.log.history(kind="Décision"), [])

    def test_decision_api_rejects_untrusted_fields(self):
        sid = self.start()
        with self.assertRaises(ValueError):
            self.log.record(sid, "Décision", "Accepté", {})
        with self.assertRaises(ValueError):
            self.log.decide(sid, "Refusé", "libre et confidentiel")
        self.assertIsNone(self.log.decision(sid))
        self.assertNotIn("confidentiel", str(self.log.history()))

    def test_concurrent_decisions_only_one_wins(self):
        from concurrent.futures import ThreadPoolExecutor
        sid = self.start()

        def decide(value):
            try:
                self.log.decide(sid, value)
                return value
            except ValueError:
                return None

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(decide, ["Accepté", "Refusé"]))
        self.assertEqual(results.count(None), 1)
        self.assertIn(self.log.decision(sid), ("Accepté", "Refusé"))
        self.assertEqual(len(self.log.history(sid, "Décision")), 1)

    def test_invalid_breakdown_never_reaches_agent(self):
        with patch("src.agent.explainer.get_llm") as llm:
            app = self.app()
            end = next(w for w in app.number_input if w.label.startswith("Fin panne"))
            end.set_value(1)
            app.sidebar.button[0].click().run()
            self.assertFalse(app.exception)
            llm.assert_not_called()
            self.assertEqual(self.log.history(kind="Solveur")[0]["status"], "Intervalle invalide")
            self.assertNotIn("sim_data", app.session_state)

    def test_invalid_and_failed_tools(self):
        sid = self.start()
        base = solve_jssp_instance(INSTANCE)
        result = replan_with_machine_breakdown(INSTANCE, base, 1, 1, 6)
        tools = {t.name: t for t in build_scheduling_tools(result, base, INSTANCE)}
        cases = [
            ("private", {}), ("get_machine_schedule", {"machine_id": 0}),
            ("get_job_impact", {"job_id": 25}), ("get_job_impact", {}),
            ("list_top_shifts", {"limit": 99}), ("get_replan_kpis", {"private": 1}),
            ("simulate_machine_restart", {"machine_id": 1, "new_restart_time": -1}),
            ("get_job_impact", {"job_id": "private"}),
        ]
        for name, args in cases:
            response = invoke_scheduling_tool(dict(name=name, args=args), tools, result, sid)
            self.assertIn("error", json.loads(response))
        with patch("src.agent.tools.replan_with_machine_breakdown", side_effect=RuntimeError("private")):
            invoke_scheduling_tool(dict(name="simulate_machine_restart",
                                        args={"machine_id": 1, "new_restart_time": 7}), tools, result, sid)
        events = self.log.history(sid, "Outil")
        self.assertEqual(len(events), len(cases) + 1)
        self.assertNotIn("private", str(events))
        self.assertTrue(all(e["duration_ms"] >= 0 and e["status"] != "OK" for e in events))

    @patch("src.agent.explainer.get_llm")
    def test_supply_tool_logged(self, llm):
        sid = self.log.start("audit_test", "Rupture de matière première", {})
        base = solve_jssp_instance(INSTANCE)
        result = replan_with_supply_delay(INSTANCE, base, 0, 1, 0, 5)
        llm.return_value.bind_tools.return_value.invoke.return_value = AIMessage(
            content="", tool_calls=[dict(id="t", name="get_job_impact", args={"job_id": 0})])
        explain_replan(result, "private", base, INSTANCE, simulation_id=sid)
        self.assertEqual(self.log.history(sid, "Outil")[0]["status"], "OK")
        self.assertNotIn("private", str(self.log.history()))

    def app(self):
        self.enterContext(patch("src.data_loader.load_j2_dataset", return_value={"instances": [INSTANCE]}))
        return AppTest.from_file("../src/ui/app.py", default_timeout=60).run()

    @patch("src.agent.explainer.get_llm", side_effect=ConnectionError("private"))
    def test_ollama_unavailable_reruns_and_validation(self, _llm):
        app = self.app()
        app.sidebar.text_area[0].set_value("private")
        app.sidebar.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertTrue(any("Ollama" in item.value for item in app.warning))
        self.assertEqual(len(app.metric), 8)
        self.assertEqual(len(app.get("plotly_chart")), 2)
        sid = app.session_state["sim_data"]["id"]
        self.assertEqual(self.log.history(sid, "Agent")[0]["status"], "Erreur")
        self.assertNotIn("private", str(self.log.history()))
        app.run()
        self.assertEqual(len(self.log.history(sid)), 4)
        app.button(key=f"accept_{sid}").click().run()
        app.run()
        self.assertEqual(self.log.decision(sid), "Accepté")
        self.assertEqual(len(self.log.history(sid, "Décision")), 1)
        app.sidebar.button[0].click().run()
        other = app.session_state["sim_data"]["id"]
        self.assertNotEqual(sid, other)
        self.assertIsNone(self.log.decision(other))
        app.selectbox(key=f"reason_{other}").select(REASONS[0]).run()
        app.button(key=f"reject_{other}").click().run()
        self.assertEqual(self.log.decision(other), "Refusé")
        app.checkbox(key="show_audit").check().run()
        app.text_input(key="audit_id").set_value(other)
        app.selectbox(key="audit_kind").select("Décision").run()
        self.assertFalse(app.exception)
        self.assertEqual(list(app.dataframe[-1].value["Statut"]), ["Refusé"])

    @patch("src.agent.explainer.get_llm")
    def test_graph_tools_and_read_only_what_if(self, llm):
        invoke = llm.return_value.bind_tools.return_value.invoke
        invoke.side_effect = [
            AIMessage(content="", tool_calls=[dict(name="get_replan_kpis", args={}, id="one")]),
            AIMessage(content="", tool_calls=[dict(name="simulate_machine_restart",
                      args={"machine_id": 1, "new_restart_time": 15}, id="two")]),
            AIMessage(content="Hypothèse"),
        ]
        app = self.app()
        app.sidebar.button[0].click().run()
        original = app.session_state["sim_data"]
        app.text_input(key="followup_question").set_value("private")
        app.button(key="ask_followup_btn").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state["sim_data"]["replan"].new_makespan, 13)
        self.assertEqual(app.session_state["sim_data"]["id"], original["id"])
        events = self.log.history(original["id"], "Outil")
        self.assertEqual([e["status"] for e in events], ["OK", "OK"])
        self.assertTrue(json.loads(events[0]["details"])["hypothèse"])
        self.assertIsNone(self.log.decision(original["id"]))
        self.assertNotIn("private", str(self.log.history()))
