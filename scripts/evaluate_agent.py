"""Run the real application graph on archived schedules. No model download."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch
from urllib.request import urlopen

from src import audit
from src.agent.graph import build_scheduling_agent
from src.solver.model import ScheduleResult, ScheduledTask
from src.solver.replanner import ReplanResult, TaskChange


def restore(run, trial):
    b = run["baseline"]
    r = trial["result"]
    base = ScheduleResult(**{**b, "tasks": [ScheduledTask(**x) for x in b["tasks"]]})
    result = ReplanResult(**{**r, "new_tasks": [ScheduledTask(**x) for x in r["new_tasks"]],
                             "changed_tasks": [TaskChange(**x) for x in r["changed_tasks"]]})
    return base, result


def evaluate(out, runs, instances, write_csv):
    path = out/"agent_evaluation.csv"
    if path.exists():
        raise FileExistsError("Archive agent_evaluation.csv before rerunning the agent.")
    model = os.environ["OLLAMA_MODEL"]
    url = os.environ["OLLAMA_BASE_URL"]
    with urlopen(url+"/api/tags", timeout=10) as response:
        digest = next(m["digest"] for m in json.load(response)["models"] if m["name"] == model)
    graph = build_scheduling_agent()
    rows = []
    questions = {
        "bilan": ("Donne le makespan initial et final, la variation signée, le retard total "
                  "et le nombre de tâches modifiées. Consulte get_replan_kpis si nécessaire. "
                  "Explique brièvement l'aléa sans inventer de cause. Aucune nouvelle simulation."),
        "erreur": ("Consulte get_machine_schedule pour la machine 999. Si cette machine est "
                   "invalide, signale-le sans proposer de créneaux ni relancer une simulation."),
    }
    # First feasible trial in archive order for each scenario. Do not select by outcome.
    targets = {}
    for run in runs:
        for trial in run["trials"]:
            if trial["result"] and trial["result"]["status"] in audit.SOLUTIONS:
                targets.setdefault(trial["kind"], (run, trial))
    if len(targets) != 3:
        raise ValueError("A scenario has no feasible solution.")
    # Redirect only the SQLite path. The actual graph, tools and LLM remain active.
    with TemporaryDirectory() as folder, patch.object(audit, "DB_PATH", Path(folder)/"log.db"):
        log = audit.AuditLog()
        for mode, question in questions.items():
            for kind, (run, trial) in targets.items():
                base, result = restore(run, trial)
                sid = log.start(run["instance"], kind, trial["params"])
                row = dict(utc=datetime.now(timezone.utc).isoformat(), mode=mode, scenario=kind,
                           instance=run["instance"], repetition=run["repetition"], model=model,
                           digest=digest, question=question, initial=base.makespan,
                           final=result.new_makespan, delta=result.makespan_delta,
                           retard=result.total_tardiness, changements=len(result.changed_tasks))
                start = perf_counter()
                try:
                    answer = graph.invoke(dict(instance=instances[run["instance"]], baseline=base,
                        replan=result, simulation_id=sid, current_time=trial["params"]["current_time"],
                        question=question, explanation=""))["explanation"]
                    status = "OK"
                except Exception as exc:
                    status, answer = type(exc).__name__, ""
                elapsed = perf_counter()-start
                calls = [{"status": e["status"], "ms": e["duration_ms"], **json.loads(e["details"])}
                         for e in reversed(log.history(sid, "Outil"))]
                row.update(seconds=round(elapsed, 3), status=status,
                           tools=json.dumps(calls, ensure_ascii=False), answer=answer)
                rows.append(row)
                write_csv(path, rows)
                print(mode, kind, status, row["seconds"], len(calls), flush=True)
