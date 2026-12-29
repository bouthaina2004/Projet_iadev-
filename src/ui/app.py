import sys
from typing import Any, Callable
import sqlite3
from time import perf_counter
from pathlib import Path
import pandas as pd
import plotly.express as px
import streamlit as st

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.agent.explainer import explain_replan
from src.agent.graph import build_scheduling_agent
from src.audit import AuditLog, EVENTS, REASONS, SOLUTIONS
from src.data_loader import load_j2_dataset
from src.solver.model import ScheduleResult, ScheduledTask, machine_ids, solve_jssp_instance
from src.solver.replanner import (
    ReplanResult,
    replan_with_machine_breakdown,
    replan_with_rush_order,
    replan_with_supply_delay,
)

st.set_page_config(page_title="Agent d'Ordonnancement de Production", layout="wide")
st.title("Agent d'Ordonnancement de Production Intelligent")
st.caption("Optimisation sous contraintes (OR-Tools CP-SAT) + Replanification + Agent LangGraph & LLM local")


@st.cache_data(show_spinner=False)
def cached_baseline_solve(instance_key: str, _instance: dict, time_limit: float) -> ScheduleResult:
    return solve_jssp_instance(_instance, time_limit_sec=time_limit)


def tasks_to_df(tasks: list[ScheduledTask], schedule_label: str) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Schedule": schedule_label,
                "Job": f"Job {t.job_id}",
                "Operation": f"Op {t.operation}",
                "Machine": f"Machine {t.machine}",
                "Start": t.start,
                "End": t.end,
                "Duration": t.duration,
                "Label": f"J{t.job_id}-O{t.operation}",
            }
            for t in tasks
        ]
    )

def plot_gantt(df: pd.DataFrame, title: str) -> None:
    if df.empty:
        st.info("Aucune tâche à afficher.")
        return

    # Tri numérique des jobs (Job 0, Job 1, ..., Job 14) pour garder un ordre propre
    unique_jobs = sorted(
        df["Job"].unique(),
        key=lambda j: int(str(j).replace("Job ", "")) if str(j).replace("Job ", "").isdigit() else 0,
    )
    palette = (
        px.colors.qualitative.Dark24
        + px.colors.qualitative.Light24
        + px.colors.qualitative.Alphabet
    )
    color_map = {job: palette[idx % len(palette)] for idx, job in enumerate(unique_jobs)}

    fig = px.timeline(
        df.assign(
            Start_dt=pd.to_datetime(df["Start"], unit="m", origin="2026-01-01"),
            Finish_dt=pd.to_datetime(df["End"], unit="m", origin="2026-01-01"),
        ),
        x_start="Start_dt",
        x_end="Finish_dt",
        y="Machine",
        color="Job",
        color_discrete_map=color_map,
        category_orders={"Job": unique_jobs},
        hover_data=["Operation", "Start", "End", "Duration"],
        title=title,
    )
    fig.update_yaxes(autorange="reversed")
    fig.update_layout(height=460, margin=dict(l=20, r=20, t=45, b=20))
    st.plotly_chart(fig, use_container_width=True)



dataset = load_j2_dataset()
instances = dataset.get("instances", [])
instance_ids = [inst.get("instance_id", f"inst_{i}") for i, inst in enumerate(instances)]
with st.sidebar:
    st.header("Paramètres de Simulation")
    selected_idx = st.selectbox(
        "Instance REALM-Bench (J2.json)",
        options=range(len(instances)),
        format_func=lambda i: f"{instance_ids[i]} ({instances[i]['num_jobs']}J / {instances[i]['num_machines']}M)",
    )
    inst = instances[selected_idx]
    machines = machine_ids(inst)
    if not machines:
        st.error("Aucune machine disponible dans cette instance.")
        st.stop()
    time_limit = st.slider("Limite temps solveur (sec)", min_value=1.0, max_value=20.0, value=5.0, step=1.0)

    default_disruptions = inst.get("disruptions", [])
    d0 = default_disruptions[0] if default_disruptions else {"machine_id": 4, "start_time": 98, "duration": 10}

    ARBITRATION_PRESETS: dict[str, tuple[float, float, float]] = {
        "Équilibré": (1.0, 1.0, 0.2),
        "Makespan prioritaire": (3.0, 0.5, 0.2),
        "Ponctualité prioritaire": (0.5, 3.0, 0.2),
        "Stabilité prioritaire": (0.5, 0.5, 2.0),
    }

    weight_keys = ("w_makespan", "w_tardiness", "w_nervousness")

    def apply_arbitration_profile() -> None:
        weights = ARBITRATION_PRESETS[st.session_state["arbitration_profile"]]
        for key, weight in zip(weight_keys, weights):
            st.session_state[key] = weight

    st.subheader("Arbitrage Multi-Critères")
    selected_preset = st.selectbox(
        "Profil d'arbitrage",
        options=list(ARBITRATION_PRESETS),
        key="arbitration_profile",
        on_change=apply_arbitration_profile,
    )
    for key, weight in zip(weight_keys, ARBITRATION_PRESETS[selected_preset]):
        st.session_state.setdefault(key, weight)

    w_makespan = st.slider(
        "Poids Makespan (w_makespan)",
        min_value=0.0,
        max_value=5.0,
        step=0.1,
        key="w_makespan",
    )
    w_tardiness = st.slider(
        "Poids Retard (w_tardiness)",
        min_value=0.0,
        max_value=5.0,
        step=0.1,
        key="w_tardiness",
    )
    w_nervousness = st.slider(
        "Poids Nervosité (w_nervousness)",
        min_value=0.0,
        max_value=5.0,
        step=0.1,
        key="w_nervousness",
    )

    st.subheader("Type d'Aléa")
    supply_label = "Rupture de matière première"
    disruption_type = st.radio(
        "Scénario à simuler",
        options=["Panne Machine", "Ordre Urgent (Rush Order)", supply_label],
        horizontal=True,
    )
    is_supply = disruption_type == supply_label
    if not is_supply:
        current_time = st.number_input("Instant courant (min)", min_value=0, max_value=5000, value=0, step=1)

    if disruption_type == "Panne Machine":
        preferred = d0.get("machine_id", 4)
        machine_id = st.selectbox("Machine ID", machines,
                                  index=machines.index(preferred) if preferred in machines else 0,
                                  key=f"breakdown_machine_{selected_idx}")
        down_start = st.number_input("Début panne (min)", min_value=0, max_value=5000, value=int(d0.get("start_time", 98)), step=1)
        down_end = st.number_input(
            "Fin panne (min)",
            min_value=1,
            max_value=5000,
            value=int(d0.get("start_time", 98)) + int(d0.get("duration", 10)),
            step=1,
        )
    elif is_supply:
        event: dict[str, Any] = next((d for d in default_disruptions if d.get("type") == "supply_delay"), {})
        prefix = f"supply_{selected_idx}"
        if event.get("resource"):
            st.caption(f"J2 · {event['resource']} · début et durée préremplis. Choisissez l’opération concernée.")
        st.caption("La rupture précède les démarrages prévus à la même minute.")
        target_job = st.selectbox("Job ID", range(len(inst["jobs"])), index=None, key=prefix+"_job")
        operations = inst["jobs"][target_job] if target_job is not None else []
        target_op = st.selectbox(
            "Opération affectée", [op.get("operation", i+1) for i, op in enumerate(operations)],
            index=None, key=f"{prefix}_op_{target_job}",
        )
        # Streamlit removes hidden widget keys. Keep a separate draft per instance.
        draft_key = f"{prefix}_times"
        start_value, duration_value = st.session_state.get(draft_key, (None, None))
        # Older sessions may have saved empty fields. Zero is a valid start.
        if start_value is None:
            start_value = int(event.get("start_time", 0))
        if duration_value is None:
            duration_value = int(event.get("duration", 20))
        current_time = st.number_input("Instant de rupture (min)", min_value=0,
                                       value=start_value, step=1, key=prefix+"_time")
        delay = st.number_input("Durée de la rupture (min)", min_value=1,
                                value=duration_value, step=1, key=prefix+"_delay")
        st.session_state[draft_key] = (current_time, delay)
        st.info(f"Réapprovisionnement à {current_time + delay} min")
    else:
        arrival_time = st.number_input("Arrivée ordre urgent (min)", min_value=0, max_value=5000, value=int(current_time), step=1)
        rush_m1 = st.selectbox("Op 1 — Machine ID", machines, key=f"rush_m1_{selected_idx}")
        rush_d1 = st.number_input("Op 1 — Durée (min)", min_value=1, max_value=1000, value=15, step=1)
        rush_m2 = st.selectbox("Op 2 — Machine ID", machines, index=min(1, len(machines) - 1),
                               key=f"rush_m2_{selected_idx}")
        rush_d2 = st.number_input("Op 2 — Durée (min)", min_value=1, max_value=1000, value=20, step=1)
        rush_due_input = st.number_input("Échéance souhaitée (0 = auto)", min_value=0, max_value=10000, value=0, step=1)

    question = st.text_area(
        "Question au chef d'atelier / Agent",
        value="Pourquoi le makespan a-t-il changé et quels sont les principaux arbitrages ?",
    )
    run_btn = st.button("Calculer & Replanifier avec l'Agent", type="primary", use_container_width=True)

# The logged values and the arguments passed to CP-SAT come from the same mapping.
solve: Callable[..., ReplanResult]
params: dict[str, Any] = dict(current_time=current_time, time_limit_sec=time_limit,
              w_makespan=w_makespan, w_tardiness=w_tardiness, w_nervousness=w_nervousness)
if is_supply:
    solve = replan_with_supply_delay
    params.update(job_id=target_job, operation=target_op, duration=delay)
elif disruption_type == "Panne Machine":
    solve = replan_with_machine_breakdown
    params.update(machine_id=machine_id, down_start=down_start, down_end=down_end)
else:
    solve = replan_with_rush_order
    params.update(arrival_time=arrival_time, rush_due_date=rush_due_input or None,
                  rush_operations=[dict(machine=rush_m1, processing_time=rush_d1),
                                   dict(machine=rush_m2, processing_time=rush_d2)])

selection = (selected_idx, disruption_type, params)
if run_btn or st.session_state.get("sim_data", {}).get("selection") != selection:
    st.session_state.pop("sim_data", None)


def agent_answer(sim: dict, prompt: str, followup: bool = False) -> str:
    sid = sim["id"]
    payload = dict(instance=inst, baseline=sim["baseline"], replan=sim["replan"],
                   simulation_id=sid)
    started = perf_counter()
    details = {"phase": "Question" if followup else "Explication"}
    try:
        if followup:
            answer = explain_replan(**payload, user_question=prompt, structured=is_supply)
        else:
            answer = build_scheduling_agent().invoke(
                dict(**payload, current_time=current_time, question=prompt)
            )["explanation"]
        status = "OK"
    except sqlite3.Error:
        raise
    except Exception as exc:
        status, answer = "Erreur", ""
        details["erreur"] = type(exc).__name__
    audit.record(sid, "Agent", status, details, round((perf_counter() - started) * 1000, 3))
    return answer


def run_simulation() -> None:
    sid = audit.start(inst["instance_id"], disruption_type, params)
    started = perf_counter()
    phase = "Planning initial"
    try:
        if is_supply and (target_job is None or target_op is None):
            audit.record(sid, "Solveur", "Cible manquante", {})
            st.warning("Renseignez le job et l’opération de la rupture.")
            return
        if "down_end" in params and down_end <= down_start:
            audit.record(sid, "Solveur", "Intervalle invalide", {})
            st.warning("La fin de panne doit suivre son début.")
            return
        baseline = cached_baseline_solve(inst["instance_id"], inst, float(time_limit))
        audit.record(sid, phase, baseline.status, {"makespan": baseline.makespan},
                     round((perf_counter() - started) * 1000, 3))
        if baseline.status not in SOLUTIONS or not baseline.tasks:
            st.error(f"Planning initial indisponible ({baseline.status}).")
            return
        phase = "Solveur"
        started = perf_counter()
        result = solve(instance=inst, baseline=baseline, **params)
    except sqlite3.Error:
        raise
    except Exception as exc:
        audit.record(sid, phase, "Erreur", {"erreur": type(exc).__name__},
                     round((perf_counter() - started) * 1000, 3))
        st.error("Calcul impossible. Vérifiez les paramètres de simulation.")
        return

    valid = result.status in SOLUTIONS and bool(result.new_tasks)
    status = result.status if valid or result.status not in SOLUTIONS else "Planning vide"
    metrics = {"opérations": len(result.new_tasks), "temps_solveur_s": result.solve_time_sec}
    if valid:
        metrics.update(makespan=result.new_makespan, delta=result.makespan_delta,
                       retard=result.total_tardiness, jobs_en_retard=result.disruption_summary["late_jobs"],
                       modifications=len(result.changed_tasks), nervosité=result.nervousness_pct,
                       décalage_moyen=result.avg_start_shift)
        for key in ("rush_due_date", "rush_tardiness", "restock_time"):
            if key in result.disruption_summary:
                metrics[key] = result.disruption_summary[key]
    audit.record(sid, phase, status, metrics, round((perf_counter() - started) * 1000, 3))
    if not valid:
        st.error(f"Aucun planning révisé disponible ({status}).")
        return
    sim = dict(id=sid, baseline=baseline, replan=result, selection=selection, explanation="")
    st.session_state["sim_data"] = sim
    sim["explanation"] = agent_answer(sim, question)


def validation(sid: str) -> None:
    st.subheader("Validation du planning")
    st.caption(f"Simulation {sid} · Décision locale, sans transmission à un ERP ou MES.")
    decision = audit.decision(sid)
    if decision:
        st.write(f"**Statut · {decision}**")
        return
    st.write("En attente de validation")
    reason = st.selectbox("Motif du refus (facultatif)", REASONS, index=None,
                          key=f"reason_{sid}", placeholder="Choisir un motif")
    left, right = st.columns(2)
    accept = left.button("Accepter le planning", key=f"accept_{sid}")
    reject = right.button("Refuser le planning", key=f"reject_{sid}")
    if accept != reject:
        try:
            audit.decide(sid, "Accepté" if accept else "Refusé", reason if reject else None)
        except ValueError as exc:
            st.warning(str(exc))
        else:
            st.rerun()


AGENT_WARNING = ("Ollama ou l’agent est indisponible. Vérifiez le serveur et le modèle local. "
                 "Le planning CP-SAT reste consultable et validable.")
AUDIT_WARNING = "Journal SQLite indisponible. Vérifiez les droits et l’espace libre du dossier data."
try:
    audit = AuditLog()
except (sqlite3.Error, OSError):
    st.error(AUDIT_WARNING)
    st.stop()

if run_btn:
    with st.spinner("Résolution du planning initial, replanification et génération de l'explication..."):
        try:
            run_simulation()
        except (sqlite3.Error, OSError):
            st.error(AUDIT_WARNING)

if "sim_data" in st.session_state:
    sim = st.session_state["sim_data"]
    base_res: ScheduleResult = sim["baseline"]
    rep_res: ReplanResult = sim["replan"]
    if not sim["explanation"]:
        st.warning(AGENT_WARNING)

    solver_status = getattr(rep_res, "status", "UNKNOWN")
    if solver_status == "OPTIMAL":
        st.success(
            "Statut solveur : **OPTIMAL** — Solution optimale garantie sous les contraintes actuelles."
        )
    elif solver_status == "FEASIBLE":
        st.warning(
            "Statut solveur : **FEASIBLE** — Meilleure solution faisable trouvée dans la limite de temps "
            "(l'optimalité globale n'est pas encore prouvée)."
        )
    else:
        st.info(f"Statut solveur : **{solver_status}**.")

    summary = rep_res.disruption_summary
    late_jobs_count = summary["late_jobs"]
    if is_supply and summary["already_started"]:
        st.info("Opération déjà commencée ou terminée à la déclaration. Son horaire est conservé.")

    row1_c1, row1_c2, row1_c3, row1_c4 = st.columns(4)
    row1_c1.metric("Makespan Initial", base_res.makespan)
    row1_c2.metric("Makespan Replanifié", rep_res.new_makespan, delta=rep_res.makespan_delta)
    row1_c3.metric("Retard Total", f"{rep_res.total_tardiness} min")
    row1_c4.metric("Jobs en retard", late_jobs_count)

    row2_c1, row2_c2, row2_c3, row2_c4 = st.columns(4)
    row2_c1.metric("Tâches Modifiées", len(rep_res.changed_tasks))
    row2_c2.metric("Nervousness", f"{rep_res.nervousness_pct}%")
    row2_c3.metric("Décalage Moyen", f"{rep_res.avg_start_shift} min")
    row2_c4.metric("Temps Solveur", f"{rep_res.solve_time_sec} s")

    tab1, tab2, tab3, tab4 = st.tabs(
        ["Gantt Replanifié", "Gantt Initial", "Tâches Modifiées", "Explication Agent LLM"]
    )

    with tab1:
        plot_gantt(tasks_to_df(rep_res.new_tasks, "Replanifié"), f"Planning Replanifié — {inst['instance_id']}")

    with tab2:
        plot_gantt(tasks_to_df(base_res.tasks, "Initial"), f"Planning Initial — {inst['instance_id']}")

    with tab3:
        if rep_res.changed_tasks:
            changes_df = pd.DataFrame(
                [
                    {
                        "Job": ch.job_id,
                        "Operation": ch.operation,
                        "Machine": ch.machine,
                        "Old Start": ch.old_start,
                        "Old End": ch.old_end,
                        "New Start": ch.new_start,
                        "New End": ch.new_end,
                        "End Delta": ch.end_delta,
                    }
                    for ch in rep_res.changed_tasks
                ]
            )
            st.dataframe(changes_df, use_container_width=True)
            col_f1, col_f2 = st.columns(2)
            with col_f1:
                job_filter = st.selectbox(
                    "Filtrer par Job",
                    options=["Tous"] + sorted(changes_df["Job"].unique().tolist()),
                    key="filter_job_changes",
                )
            with col_f2:
                mach_filter = st.selectbox(
                    "Filtrer par Machine",
                    options=["Toutes"] + sorted(changes_df["Machine"].unique().tolist()),
                    key="filter_mach_changes",
                )
            filtered_df = changes_df.copy()
            if job_filter != "Tous":
                filtered_df = filtered_df[filtered_df["Job"] == job_filter]
            if mach_filter != "Toutes":
                filtered_df = filtered_df[filtered_df["Machine"] == mach_filter]
            if job_filter != "Tous" or mach_filter != "Toutes":
                st.dataframe(filtered_df, use_container_width=True)
        else:
            st.info("Aucune tâche modifiée.")

    with tab4:
        st.markdown("### Réponse de l'Agent")
        st.write(sim["explanation"] or AGENT_WARNING)
        st.divider()
        st.markdown("#### Questions interactives (avec outils d'inspection)")
        follow_up_q = st.text_input(
            "Poser une question ciblée (ex. machine, job, plus gros décalages)",
            key="followup_question",
            placeholder="Ex: Quelles tâches ont été modifiées sur la machine 4 et quel est l'impact sur le Job 0 ?",
        )
        if st.button("Interroger l'Agent", key="ask_followup_btn"):
            if follow_up_q.strip():
                with st.spinner("Consultation des outils d'ordonnancement..."):
                    try:
                        tool_answer = agent_answer(sim, follow_up_q.strip(), followup=True)
                    except (sqlite3.Error, OSError):
                        tool_answer = AUDIT_WARNING
                st.markdown("**Réponse ciblée :**")
                st.write(tool_answer or AGENT_WARNING)
            else:
                st.warning("Saisis une question avant de lancer l'agent.")
    try:
        validation(sim["id"])
    except sqlite3.Error:
        st.error(AUDIT_WARNING)
else:
    st.info("Configure les paramètres dans la barre latérale à gauche puis clique sur **Calculer & Replanifier avec l'Agent**.")

with st.expander("Historique et audit"):
    if st.checkbox("Consulter le journal local", key="show_audit"):
        sid_filter = st.text_input("Identifiant de simulation (vide pour toutes)", key="audit_id")
        kind = st.selectbox("Type d’événement", ["Tous", *EVENTS], key="audit_kind")
        page = st.number_input("Page (100 événements)", min_value=1, step=1)
        try:
            rows = audit.history(sid_filter.strip(), "" if kind == "Tous" else kind, (page - 1) * 100)
            if rows:
                st.dataframe(pd.DataFrame(rows).rename(columns={
                    "utc": "Date et heure (UTC)", "simulation": "Simulation", "instance": "Instance",
                    "scenario": "Aléa", "kind": "Événement", "status": "Statut",
                    "duration_ms": "Durée (ms)", "details": "Détails",
                }), hide_index=True)
            else:
                st.info("Aucun événement sur cette page.")
        except sqlite3.Error:
            st.error(AUDIT_WARNING)
