import os
import re
from typing import Any
from dotenv import load_dotenv
from langchain_ollama import ChatOllama
import json
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from src.agent.tools import build_scheduling_tools, invoke_scheduling_tool
from src.solver.model import ScheduleResult
from src.solver.replanner import ReplanResult

load_dotenv()


def get_llm() -> ChatOllama:
    model_name = os.getenv(
        "OLLAMA_MODEL", "qwen2.5:1.5b-instruct"
    )

    base_url = os.getenv(
        "OLLAMA_BASE_URL", "http://localhost:11434"
    )

    return ChatOllama(
        model=model_name,
        base_url=base_url,
        temperature=0.2,
        num_ctx=4096,
        num_predict=900,
        client_kwargs={"timeout": 60},
    )

def _sanitize_agent_response(text: str) -> str:
    """Évite les listes interminables, les répétitions et les coupures en plein mot."""
    cleaned = text.strip()
    if not cleaned:
        return cleaned

    seen_signatures: set[str] = set()
    kept_lines: list[str] = []
    numbered_count = 0

    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line:
            if kept_lines and kept_lines[-1] != "":
                kept_lines.append("")
            continue

        # Limite les listes numérotées à 5 points maximum
        if re.match(r"^\d+[\.)]\s*", line):
            numbered_count += 1
            if numbered_count > 5:
                break

        # Preserve otherwise identical statements about different jobs or times.
        sig = re.sub(r"^\d+[.)]\s+", "", line.casefold())
        if sig in seen_signatures:
            continue
        seen_signatures.add(sig)

        kept_lines.append(raw_line.rstrip())

    result = "\n".join(kept_lines).strip()

    # A valid metric can end with a number and no punctuation.
    lines = [ln for ln in result.splitlines() if ln.strip()]
    if lines:
        last = lines[-1].strip()
        unclosed_md = last.count("**") % 2 == 1
        if re.fullmatch(r"\d+[.)]\s*\*?", last) or unclosed_md:
            result = "\n".join(lines[:-1]).strip()

    return result

def _structured_report(result: ReplanResult, focus: str) -> str:
    """Only a section key can come from the model. All figures come from CP-SAT."""
    d = result.disruption_summary
    weights = d["objective_weights"]
    extra = ""
    if d["event_type"] == "machine_breakdown":
        cause = (f"**Panne machine** — La machine {d['machine_id']} est indisponible "
                 f"de {d['down_start']} à {d['down_end']} min. Aucune opération sur cette "
                 "machine ne peut chevaucher la panne.")
    elif d["event_type"] == "rush_order":
        cause = (f"**Ordre urgent** — L’ordre {d['rush_job_id']} ajoute {d['num_rush_ops']} "
                 f"opérations à partir de {d['release_time']} min. Échéance à {d['rush_due_date']} min. "
                 f"Retard de cet ordre seul — {d['rush_tardiness']} min.")
    else:
        rule = ("Opération déjà commencée ou terminée, horaire conservé."
                if d["already_started"] else "Seule cette opération doit attendre la matière.")
        cause = (f"**Rupture de matière** à {d['current_time']} min pendant {d['duration']} min. "
                 f"Réapprovisionnement à {d['restock_time']} min. Ordre {d['job_id']}, opération "
                 f"{d['operation']} prévue à {d['original_start']} min et replanifiée à {d['new_start']} min. "
                 f"{rule} La machine reste disponible pour les autres ordres.")
        operations = ", ".join(map(str, d["changed_job_operations"])) or "aucune"
        extra = f" Opérations déplacées de l’ordre {d['job_id']} — {operations}."
    sections = {
        "cause": cause,
        "delais": (
            f"**Délais** — Makespan initial de {result.old_makespan} min, révisé à "
            f"{result.new_makespan} min ({result.makespan_delta:+d} min). "
            f"Retard cumulé de {d['tardiness_before']} à {result.total_tardiness} min. "
            f"Ordres en retard après recalcul — {d['late_jobs']}."
        ),
        "stabilite": (
            f"**Stabilité** — {len(result.changed_tasks)} opérations déplacées "
            f"({result.nervousness_pct} %). Décalage absolu moyen par opération modifiée "
            f"de {result.avg_start_shift} min. Décalage absolu cumulé de {d['total_start_shift']} min."
            f"{extra}"
        ),
        "arbitrage": (
            f"**Arbitrage** — CP-SAT cherche à minimiser la somme pondérée du makespan "
            f"(× {weights['w_makespan']}), du retard (× {weights['w_tardiness']}) et des "
            f"déplacements (× {weights['w_nervousness']}). Statut **{result.status}**."
        ),
    }
    key = focus.strip().lower()
    first = sections.pop(key if key in sections else "cause")
    return "\n\n".join([first, *sections.values()])


def _tool_detail(name: str, data: dict) -> str:
    """Render only trusted tool fields, without repeating the general KPI report."""
    if "error" in data:
        return f"Consultation impossible ({data['error']})."
    if name == "get_machine_schedule":
        lines = [f"- Ordre {t['job_id']}, opération {t['operation']} de {t['start']} à {t['end']} min."
                 for t in data["tasks"]]
        return f"**Machine {data['machine_id']}**\n" + "\n".join(lines)
    if name in ("list_top_shifts", "get_job_impact"):
        job = name == "get_job_impact"
        title = f"Ordre {data['job_id']}" if job else "Principaux déplacements"
        changes = data["changes"] if job else data["shifts"]
        lines = [f"- Ordre {c.get('job_id', data.get('job_id'))}, opération {c['operation']} "
                 f"sur machine {c['machine']} de {c['old_start']}–{c['old_end']} "
                 f"à {c['new_start']}–{c['new_end']} min ({c['end_delta']:+d} min)."
                 for c in changes]
        return f"**{title}**\n" + ("\n".join(lines) or "Aucun déplacement.")
    if name == "simulate_machine_restart":
        return (f"**Hypothèse** — Reprise de la machine {data['machine_id']} à "
                f"{data['simulated_restart_time']} min. Makespan simulé de "
                f"{data['simulated_makespan']} min ({data['delta_vs_current_replan']:+d} min). "
                f"Retard cumulé de {data['simulated_total_tardiness']} min. Planning courant inchangé.")
    return ""


def explain_replan(
    replan: ReplanResult,
    user_question: str = "",
    baseline: ScheduleResult | None = None,
    instance: dict | None = None,
    max_tool_rounds: int = 4,
    simulation_id: str | None = None,
    structured: bool = True,
) -> str:
    """Uses a local LLM with scheduling tools to explain replanning trade-offs grounded in solver output."""
    tools = build_scheduling_tools(replan=replan, baseline=baseline, instance=instance)
    tool_map = {t.name: t for t in tools}

    base_llm = get_llm()
    llm_with_tools = (
        base_llm.bind_tools(tools)
        if hasattr(base_llm, "bind_tools")
        else base_llm
    )

    system_prompt = (
        "Tu es un assistant pour un chef d'atelier. Réponds toujours en français, de manière claire, structurée et concise. "
        "Utilise tes outils dès que la question porte sur une machine précise, un job précis, les plus gros décalages, "
        "les KPI ou une simulation 'et si' (redémarrage anticipé ou retardé d'une machine via simulate_machine_restart). "
        "RÈGLE ABSOLUE : Les données retournées par le solveur et les outils sont la vérité absolue. "
        "Ne signale JAMAIS de 'divergence' ou de 'correction' dans les heures du JSON. "
        "L'unité de temps de l'atelier est toujours la minute (jamais 'heure'). "
        "Sois direct et synthétique : écris un court résumé (3 à 5 points maximum, sans jamais répéter le même point ni couper une phrase en cours de route)."
        "Pour les tâches modifiées d'un job, indique toujours l'ancien créneau, le nouveau créneau et le delta. "
        "Recopie exactement les valeurs numériques fournies sans inventer de chiffres ni faire de calculs approximatifs."
    )

    if structured:
        system_prompt = (
            "Choisis la rubrique à présenter en premier dans le bilan du planning. "
            "Réponds par un seul mot parmi cause, delais, stabilite, arbitrage. "
            "Pour une demande ciblée sur un job, une machine ou les plus grands décalages, "
            "appelle l'outil correspondant. Ne simule un redémarrage que sur demande explicite."
        )

    summary_context = {
        "solver_status": replan.status,
        "disruption": replan.disruption_summary,
        "makespan_before": replan.old_makespan,
        "makespan_after": replan.new_makespan,
        "makespan_delta": f"{replan.makespan_delta:+d}",
        "total_changed_tasks": len(replan.changed_tasks),
        "nervousness_pct": replan.nervousness_pct,
        "total_tardiness": replan.total_tardiness,
    }

    messages: list[BaseMessage] = [
        SystemMessage(content=system_prompt),
        HumanMessage(
            content=(
                f"Initial summary:\n{json.dumps(summary_context, ensure_ascii=False)}\n\n"
                f"Workshop manager question: {user_question or 'Summarize what changed and why.'}"
            )
        ),
    ]

    def ask(**options: Any) -> AIMessage:
        reply = llm_with_tools.invoke(messages, **options)
        if not isinstance(reply, AIMessage):
            raise ValueError("Réponse du modèle invalide.")
        for invalid in reply.invalid_tool_calls:
            invoke_scheduling_tool({"name": invalid.get("name"), "error": True},
                                   tool_map, replan, simulation_id)
        return reply

    if structured:
        response = ask(options={"num_predict": 100})
        report = _structured_report(replan, response.text)
        extras: list[str] = []
        if response.invalid_tool_calls:
            extras.append("La demande de consultation est invalide.")
        if max_tool_rounds > 0:
            for call in response.tool_calls:
                details = json.loads(invoke_scheduling_tool(call, tool_map, replan, simulation_id))
                detail = _tool_detail(call["name"], details)
                if detail and detail not in extras:
                    extras.append(detail)
        return "\n\n".join([report, *extras])

    response = ask()
    rounds = 0

    while getattr(response, "tool_calls", None) and rounds < max_tool_rounds:
        messages.append(response)
        for tc in response.tool_calls:
            tool_name = tc.get("name", "")
            tool_id = tc.get("id") or tool_name
            tool_output = invoke_scheduling_tool(tc, tool_map, replan, simulation_id)

            messages.append(
                ToolMessage(
                    content=str(tool_output),
                    tool_call_id=tool_id,
                )
            )

        rounds += 1
        response = ask()

    if response.tool_calls or response.invalid_tool_calls:
        raise ValueError("Appels d’outils non résolus.")
    answer = _sanitize_agent_response(response.text)
    if not answer:
        raise ValueError("Réponse du modèle vide ou incomplète.")
    return answer
