"""Replay structural checks and aggregate the raw CP-SAT results without re-solving."""
import hashlib
import json
from pathlib import Path
from collections import Counter, defaultdict
from statistics import mean, median, stdev


def tasks_by_key(tasks):
    return {(t["job_id"], t["operation"]): t for t in tasks}


def check(inst, base, trial):
    kind, p, result = trial["kind"], trial["params"], trial["result"]
    tasks = result["new_tasks"]
    by_key = tasks_by_key(tasks)
    jobs = list(inst["jobs"])
    if kind == "rush_order":
        jobs.append(p["rush_operations"])
    groups = defaultdict(list)
    for task in tasks:
        groups[task["machine"]].append((task["start"], task["end"]))
    overlap_free = all(a[1] <= b[0] for group in groups.values()
                       for a, b in zip(sorted(group), sorted(group)[1:]))
    structure = len(tasks) == len(by_key) == sum(map(len, jobs))
    precedence = True
    for j, job in enumerate(jobs):
        end = 0
        for op_index, op in enumerate(job, 1):
            task = by_key.get((j, op_index))
            if not task:
                return False, False, overlap_free, False
            structure &= (task["machine"] == op["machine"] and
                          task["end"]-task["start"] == op["processing_time"])
            precedence &= task["start"] >= end
            end = task["end"]
    if kind == "machine_breakdown":
        specific = all(b <= p["down_start"] or a >= p["down_end"]
                       for a, b in groups[p["machine_id"]])
    elif kind == "rush_order":
        specific = by_key[len(jobs)-1, 1]["start"] >= max(p["arrival_time"], p["current_time"])
    else:
        old = tasks_by_key(base["tasks"])
        key = p["job_id"], p["operation"]
        now = p["current_time"]
        specific = (old[key]["start"] > now and by_key[key]["start"] >= now+p["duration"]
                    and all(by_key[k] == t if t["start"] < now else by_key[k]["start"] >= now
                            for k, t in old.items()))
    return structure, precedence, overlap_free, specific


def make_row(run, inst, trial, position):
    b, r, kind, p = run["baseline"], trial["result"], trial["kind"], trial["params"]
    meta = run["meta"]
    event = next((e for e in inst["disruptions"] if e["type"] == kind), None)
    origin = "simulation" if not event else ("J2 + cible simulée" if kind == "supply_delay" else "J2")
    operations = sum(map(len, inst["jobs"]))
    row = dict(instance=run["instance"], repetition=run["repetition"], position=position,
               jobs=inst["num_jobs"], machines=inst["num_machines"], operations=operations,
               scenario=kind, origin=origin, parameters=json.dumps(p, sort_keys=True),
               selection_seed=meta["selection_seed"], cp_sat_seed=meta["cp_sat_seed"],
               limit_s=meta["limit"], **meta["weights"], baseline_status=b["status"],
               baseline_sha256=hashlib.sha256(json.dumps(b["tasks"], sort_keys=True).encode()).hexdigest(),
               baseline_wall_s=round(run["baseline_s"], 4),
               baseline_makespan=b["makespan"] if b["tasks"] else None,
               status=r["status"] if r else "SKIPPED", solve_s=r["solve_time_sec"] if r else None)
    if not r or r["status"] not in {"FEASIBLE", "OPTIMAL"}:
        return row
    d = r["disruption_summary"]
    checks = check(inst, b, trial)
    delta = r["makespan_delta"]
    last_end = max(t["end"] for t in r["new_tasks"])
    if kind == "machine_breakdown":
        row["baseline_conflict"] = any(
            t["machine"] == p["machine_id"] and t["start"] < p["down_end"] and t["end"] > p["down_start"]
            for t in b["tasks"])
    elif kind == "supply_delay":
        row["baseline_conflict"] = d["original_start"] < d["restock_time"]
    # Preserve the returned KPI even if the CP-SAT upper-bound variable has slack.
    row.update(last_end_min=last_end, makespan_slack_min=r["new_makespan"]-last_end,
               last_end_delta_min=last_end-b["makespan"])
    row.update(jobs_after=inst["num_jobs"]+int(kind == "rush_order"),
               operations_after=len(r["new_tasks"]), makespan=r["new_makespan"],
               delta_min=delta, abs_delta_min=abs(delta), delta_pct=100*delta/b["makespan"],
               tardiness_min=r["total_tardiness"], late_jobs=d["late_jobs"],
               changed=len(r["changed_tasks"]), changed_pct=100*len(r["changed_tasks"])/operations,
               nervousness_pct=r["nervousness_pct"], mean_shift_min=r["avg_start_shift"],
               total_abs_shift_min=sum(abs(c["new_start"]-c["old_start"]) for c in r["changed_tasks"]),
               routing_ok=checks[0], precedence_ok=checks[1], no_overlap=checks[2],
               scenario_ok=checks[3], constraints_ok=all(checks),
               target_old_start=d.get("original_start"), target_new_start=d.get("new_start"),
               restock=d.get("restock_time"), rush_due=d.get("rush_due_date"),
               rush_tardiness=d.get("rush_tardiness"))
    return row


def aggregate(rows):
    metrics = ("baseline_makespan", "makespan", "delta_min", "abs_delta_min", "delta_pct",
               "tardiness_min", "late_jobs", "changed", "changed_pct", "nervousness_pct",
               "mean_shift_min", "total_abs_shift_min", "solve_s",
               "last_end_min", "makespan_slack_min", "last_end_delta_min")
    for name in sorted({r["scenario"] for r in rows}):
        group = [r for r in rows if r["scenario"] == name]
        counts = Counter(r["status"] for r in group)
        feasible = counts["FEASIBLE"] + counts["OPTIMAL"]
        for metric in metrics:
            values = [r[metric] for r in group if r.get(metric) is not None]
            yield dict(scenario=name, attempts=len(group), feasible=feasible,
                       feasibility_pct=100*feasible/len(group), statuses=json.dumps(counts, sort_keys=True),
                       validated=sum(r.get("constraints_ok", False) for r in group),
                       metric=metric, n=len(values), mean=mean(values) if values else None,
                       median=median(values) if values else None, minimum=min(values, default=None),
                       maximum=max(values, default=None), sample_sd=stdev(values) if len(values)>1 else None)


def export(out, runs, instances, write_csv):
    if len(runs) != 9 or len({run["instance"] for run in runs}) != 3:
        raise ValueError("Incomplete capture: expected three blocks of three references")
    digest = hashlib.sha256((Path(__file__).resolve().parents[1]/"data/J2.json").read_bytes()).hexdigest()
    settings = {}
    references = set()
    for run in runs:
        key = run["instance"], run["repetition"]
        if key in references or run["repetition"] not in (1, 2, 3):
            raise ValueError(f"Invalid reference {key}")
        references.add(key)
        if run["meta"]["dataset_sha256"] != digest:
            raise ValueError("The J2 file differs from the capture")
        if sorted(t["kind"] for t in run["trials"]) != ["machine_breakdown", "rush_order", "supply_delay"]:
            raise ValueError(f"Missing or duplicate scenario for {key}")
        for trial in run["trials"]:
            case = run["instance"], trial["kind"]
            if settings.setdefault(case, trial["params"]) != trial["params"]:
                raise ValueError(f"Parameters changed for {case}")
    rows = [make_row(run, instances[run["instance"]], trial, pos)
            for run in runs for pos, trial in enumerate(run["trials"], 1)]
    write_csv(out/"benchmark_raw.csv", rows)
    write_csv(out/"benchmark_summary.csv", list(aggregate(rows)))
    print("Statuts", Counter(r["status"] for r in rows))
    print("Contrôles", Counter(r.get("constraints_ok") for r in rows))
