"""Run sequential CP-SAT trials. Export and agent phases reuse the saved schedules."""
import argparse
import csv
from dataclasses import asdict
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import platform
import random
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import ortools
from ortools.sat.python import cp_model
from src.data_loader import load_j2_dataset
from src.solver.model import machine_ids, solve_jssp_instance
from src.solver.replanner import (
    replan_with_machine_breakdown, replan_with_rush_order, replan_with_supply_delay,
)

SEED = 20261228
LIMIT = 5.0
WEIGHTS = dict(w_makespan=1.0, w_tardiness=1.0, w_nervousness=0.2)
SOLVERS = dict(machine_breakdown=replan_with_machine_breakdown,
               rush_order=replan_with_rush_order, supply_delay=replan_with_supply_delay)
OK = {"FEASIBLE", "OPTIMAL"}


def select(instances):
    rng = random.Random(SEED)
    pool = sorted(instances, key=lambda i: i["instance_id"])
    chosen = []
    for kind in ("machine_breakdown", "supply_delay", None):
        eligible = [i for i in pool if not kind or any(e["type"] == kind for e in i["disruptions"])]
        def rank(i):
            return (not (i["num_jobs"] == i["num_machines"] == 15), sum(map(len, i["jobs"])))
        best = min(map(rank, eligible))
        item = rng.choice([i for i in eligible if rank(i) == best])
        chosen.append(item)
        pool.remove(item)
    return chosen


def scenarios(inst):
    events = {e["type"]: e for e in inst["disruptions"]}
    machines = machine_ids(inst)
    fault = events.get("machine_breakdown", dict(machine_id=machines[3], start_time=98, duration=10))
    assert fault["machine_id"] in machines
    delay = events.get("supply_delay", dict(start_time=22, duration=21))
    # A job's cumulative processing time bounds the next start independently of CP-SAT.
    candidates = []
    for j, job in enumerate(inst["jobs"]):
        work = 0
        for op in job:
            if work > delay["start_time"]:
                candidates.append((work, j, op["operation"]))
            work += op["processing_time"]
    _, job_id, operation = min(candidates)
    return {
        "machine_breakdown": dict(machine_id=fault["machine_id"], down_start=fault["start_time"],
                                  down_end=fault["start_time"] + fault["duration"], current_time=0),
        "rush_order": dict(arrival_time=0, current_time=0, rush_due_date=None,
                           rush_operations=[dict(machine=m, processing_time=t)
                                            for m, t in zip(machines[:2], (15, 20))]),
        "supply_delay": dict(job_id=job_id, operation=operation, current_time=delay["start_time"],
                             duration=delay["duration"]),
    }


def capture(out):
    instances = select(load_j2_dataset()["instances"])
    p = cp_model.CpSolver().parameters
    cpu = Path("/sys/fs/cgroup/cpu.max").read_text().split()
    mem = int(Path("/sys/fs/cgroup/memory.max").read_text())
    if int(cpu[0]) / int(cpu[1]) != 1.5 or mem != 1280 * 1024**2:
        raise RuntimeError("Expected 1.5 CPUs and 1280 MiB in cgroup v2")
    meta = dict(utc=datetime.now(timezone.utc).isoformat(), python=platform.python_version(),
                ortools=ortools.__version__, cpu=cpu, memory=mem, selection_seed=SEED,
                cp_sat_seed=p.random_seed, baseline_workers=p.num_search_workers,
                replan_workers=2, weights=WEIGHTS, limit=LIMIT,
                dataset_sha256=hashlib.sha256((ROOT/"data/J2.json").read_bytes()).hexdigest())
    print(meta, flush=True)
    with gzip.open(out/"schedules.jsonl.gz", "xt", encoding="utf-8") as stream:
        for inst in instances:
            params = scenarios(inst)
            for rep in range(1, 4):
                start = perf_counter()
                base = solve_jssp_instance(inst, LIMIT)
                run = dict(meta=meta, instance=inst["instance_id"], repetition=rep,
                           baseline_s=perf_counter()-start, baseline=asdict(base), trials=[])
                order = list(params)
                # Rotate each scenario through each position once per instance.
                for kind in order[rep-1:] + order[:rep-1]:
                    args = params[kind]
                    result = None
                    if base.status in OK:
                        result = SOLVERS[kind](inst, base, **args, **WEIGHTS, time_limit_sec=LIMIT)
                    print(run["instance"], rep, base.status, base.makespan, kind,
                          (result.status, result.new_makespan) if result else "SKIPPED", flush=True)
                    run["trials"].append(dict(kind=kind, params=args, result=asdict(result) if result else None))
                stream.write(json.dumps(run, separators=(",", ":")) + "\n")
                stream.flush()


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=["capture", "export", "agent"])
    parser.add_argument("--out", type=Path, default=ROOT/"results")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if args.phase == "capture":
        capture(args.out)
        return
    with gzip.open(args.out/"schedules.jsonl.gz", "rt", encoding="utf-8") as stream:
        runs = [json.loads(line) for line in stream]
    instances = {i["instance_id"]: i for i in load_j2_dataset()["instances"]}
    if args.phase == "export":
        from analyze import export
        export(args.out, runs, instances, write_csv)
    else:
        from evaluate_agent import evaluate
        evaluate(args.out, runs, instances, write_csv)


if __name__ == "__main__":
    main()
