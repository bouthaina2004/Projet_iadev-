import json
import unittest
from unittest.mock import patch

from langchain_core.messages import AIMessage, ToolMessage

from src.agent.explainer import explain_replan
from src.agent.graph import build_scheduling_agent, node_replan_breakdown
from src.agent.tools import build_scheduling_tools, invoke_scheduling_tool
from src.solver.model import solve_jssp_instance
from src.solver.replanner import (
    replan_with_machine_breakdown, replan_with_rush_order, replan_with_supply_delay,
)


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.instance = {"jobs": [[{"machine": 1, "processing_time": 4},
                                   {"machine": 2, "processing_time": 3}]]}
        self.base = solve_jssp_instance(self.instance)
        self.result = replan_with_machine_breakdown(self.instance, self.base, 1, 1, 6)
        self.tools = {t.name: t for t in build_scheduling_tools(self.result, self.base, self.instance)}
        self.llm = self.enterContext(patch("src.agent.explainer.get_llm"))
        self.invoke = self.llm.return_value.bind_tools.return_value.invoke

    def explain(self, **kwargs):
        # Exercise the free-form follow-up path independently of the initial report.
        kwargs.setdefault("structured", False)
        return explain_replan(self.result, instance=self.instance, baseline=self.base, **kwargs)

    def test_graph_solves_missing_plans(self):
        self.invoke.return_value = AIMessage(content="Planning recalculé.")
        result = build_scheduling_agent().invoke(dict(instance=self.instance, baseline=None,
                    replan=None, machine_id=1, down_start=1, down_end=6, current_time=0,
                    question="Quel impact ?", explanation=""))
        self.assertEqual(result["baseline"].makespan, 7)
        self.assertEqual(result["replan"].new_makespan, 13)
        self.assertIn("Panne machine", result["explanation"])
        self.assertIn("Makespan initial de 7 min, révisé à 13 min (+6 min)", result["explanation"])
        self.assertEqual(node_replan_breakdown({"replan": None}), {})

    def test_tool_results_match_schedule(self):
        def call(name, **args):
            return json.loads(invoke_scheduling_tool({"name": name, "args": args},
                                                     self.tools, self.result, None))

        self.assertEqual(call("get_machine_schedule", machine_id=1)["tasks"][0]["start"], 6)
        self.assertEqual(len(call("get_job_impact", job_id=0)["changes"]), 2)
        self.assertEqual(call("get_replan_kpis")["makespan_delta"], 6)
        self.assertEqual(call("list_top_shifts", limit=1)["shifts"][0]["start_shift"], 6)
        self.assertEqual(call("simulate_machine_restart", machine_id=1, new_restart_time=3)
                         ["simulated_makespan"], 10)
        self.assertEqual(self.result.new_makespan, 13)

    def test_malformed_or_empty_response(self):
        for reply in (None, {"content": "incorrect"}, AIMessage(content="  "),
                      AIMessage(content="**incomplet"),
                      AIMessage(content="", invalid_tool_calls=[
                          dict(name="get_job_impact", args="{", id="x", error="JSON")])):
            self.invoke.return_value = reply
            with self.subTest(reply=reply), self.assertRaises(ValueError):
                self.explain()

    def test_repetition_preserves_distinct_numbers(self):
        self.invoke.return_value = AIMessage(
            content="Job 1 décalé de 5 minutes.\nJob 1 décalé de 5 minutes.\n\nJob 2 décalé de 8 minutes.\n3.")
        self.assertEqual(self.explain(), "Job 1 décalé de 5 minutes.\nJob 2 décalé de 8 minutes.")

    def test_tool_loop_bounded(self):
        self.invoke.return_value = AIMessage(content="", tool_calls=[
            dict(name="get_replan_kpis", args={}, id="t")])
        with self.assertRaises(ValueError):
            self.explain(max_tool_rounds=2)
        self.assertEqual(self.invoke.call_count, 3)

    def test_invalid_tool_then_recovery(self):
        self.invoke.side_effect = [
            AIMessage(content="", tool_calls=[dict(name="unknown", args={}, id="t")]),
            AIMessage(content="Outil indisponible."),
        ]
        self.assertEqual(self.explain(), "Outil indisponible.")
        last = self.invoke.call_args.args[0][-1]
        self.assertIsInstance(last, ToolMessage)
        self.assertEqual(json.loads(last.content)["error"], "Outil inconnu")

    def test_connection_failures_propagate_to_ui(self):
        for exc in (TimeoutError, ConnectionError):
            self.invoke.side_effect = exc("offline")
            with self.subTest(exc=exc), self.assertRaises(exc):
                self.explain()

    def test_supply_report_uses_solver_numbers(self):
        self.result = replan_with_supply_delay(self.instance, self.base, 0, 1, 0, 8)
        self.invoke.return_value = AIMessage(content="999", tool_calls=[
            dict(name="get_job_impact", args={"job_id": -1}, id="t")])
        report = self.explain(structured=True)
        self.assertIn("Réapprovisionnement à 8 min", report)
        self.assertIn("Paramètres invalides", report)
        self.assertNotIn("999", report)

    def test_rush_context_includes_deadline(self):
        self.result = replan_with_rush_order(self.instance, self.base,
            [{"machine": 2, "processing_time": 4}], arrival_time=10, rush_due_date=12)
        self.invoke.return_value = AIMessage(content="Retard de 2 minutes.")
        self.explain()
        context = self.invoke.call_args.args[0][1].content
        self.assertIn('"rush_due_date": 12', context)
        self.assertIn('"rush_tardiness": 2', context)

    def test_structured_reports_omit_untrusted_free_text(self):
        rush = replan_with_rush_order(self.instance, self.base,
            [{"machine": 2, "processing_time": 4}], arrival_time=10, rush_due_date=12)
        for result, title in ((self.result, "Panne machine"), (rush, "Ordre urgent")):
            for text in ("Makespan final: 999", "répétition\nrépétition", "Number of",
                         "Le retard total est de 9999", "", "stabilite"):
                with self.subTest(title=title, text=text):
                    self.invoke.return_value = AIMessage(content=text)
                    report = explain_replan(result, baseline=self.base, instance=self.instance)
                    self.assertIn(title, report)
                    self.assertEqual(report.count("Makespan initial"), 1)
                    self.assertIn(f"révisé à {max(t.end for t in result.new_tasks)} min", report)
                    self.assertIn(f"Retard cumulé de 0 à {result.total_tardiness} min", report)
                    self.assertNotIn("999", report)
                    self.assertNotIn("Number of", report)
                    self.assertNotIn("répétition", report)
                    self.assertTrue(report.endswith("."))

    def test_mean_is_not_total_even_if_model_confuses_them(self):
        self.invoke.return_value = AIMessage(content="Total start shift: 6.0 minutes")
        report = self.explain(structured=True)
        self.assertIn("Décalage absolu moyen par opération modifiée de 6.0 min", report)
        self.assertIn("Décalage absolu cumulé de 12 min", report)
        self.assertNotIn("Total start shift", report)

    def test_structured_tool_output_is_in_french(self):
        call = dict(name="get_machine_schedule", args={"machine_id": 1}, id="one")
        self.invoke.return_value = AIMessage(content="English text", tool_calls=[call, call])
        report = self.explain(structured=True)
        self.assertEqual(report.count("Ordre 0, opération 1 de 6 à 10 min"), 1)
        self.assertNotIn("English", report)
