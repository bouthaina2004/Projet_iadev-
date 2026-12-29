"""Validate archived Cmax and optionally run three separate, binding supply cases."""
import argparse
from dataclasses import asdict
import gzip
import json
from pathlib import Path

from benchmark import ROOT, LIMIT, WEIGHTS, load_j2_dataset, write_csv
from analyze import make_row
from src.solver.model import ScheduleResult, ScheduledTask
from src.solver.replanner import replan_with_supply_delay


def verify(runs):
    counts = {"baseline": 0, "replanned": 0}
    for run in runs:
        baseline = run["baseline"]
        if baseline["tasks"]:
            initial = max(t["end"] for t in baseline["tasks"])
            if baseline["makespan"] != initial:
                raise ValueError((run["instance"], run["repetition"], "baseline"))
            counts["baseline"] += 1
        for trial in run["trials"]:
            r = trial["result"]
            if r and r["new_tasks"]:
                end = max(t["end"] for t in r["new_tasks"])
                if (r["old_makespan"] != baseline["makespan"] or r["new_makespan"] != end
                        or r["makespan_delta"] != end - baseline["makespan"]):
                    raise ValueError((run["instance"], run["repetition"], trial["kind"]))
                counts["replanned"] += 1
    print("Exact makespans:", counts)


def binding_supply(out, runs):
    instances = {i["instance_id"]: i for i in load_j2_dataset()["instances"]}
    rows = []
    with gzip.open(out/"active_supply.jsonl.gz", "xt", encoding="utf8") as stream:
        for run in runs:
            if run["repetition"] != 1:
                continue
            inst = instances[run["instance"]]
            b = run["baseline"]
            base = ScheduleResult(b["status"], b["makespan"], [ScheduledTask(**t) for t in b["tasks"]])
            # Same job and operation as in the paired experiment. Change only the window.
            params = next(t["params"] for t in run["trials"] if t["kind"] == "supply_delay")
            target = next(t for t in base.tasks if (t.job_id, t.operation) ==
                          (params["job_id"], params["operation"]))
            params = dict(params, current_time=target.start-1, duration=21)
            r = replan_with_supply_delay(inst, base, **params, **WEIGHTS, time_limit_sec=LIMIT)
            trial = dict(kind="supply_delay", params=params, result=asdict(r))
            extra = dict(run, trials=[trial])
            stream.write(json.dumps(extra) + "\n")
            verify([extra])
            row = make_row(extra, inst, trial, 1)
            row["origin"] = "simulation ciblée hors campagne"
            rows.append(row)
            print(run["instance"], target.start, params["current_time"]+21, r.status,
                  row.get("target_new_start"), row.get("constraints_ok"), flush=True)
    write_csv(out/"active_supply.csv", rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT/"results/corrected")
    parser.add_argument("--active", action="store_true")
    args = parser.parse_args()
    with gzip.open(args.out/"schedules.jsonl.gz", "rt", encoding="utf8") as archive:
        runs = [json.loads(line) for line in archive]
    verify(runs)
    if args.active:
        binding_supply(args.out, runs)
