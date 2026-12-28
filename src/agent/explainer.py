import os
from dotenv import load_dotenv
from langchain_ollama import ChatOllama
import json
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_protocol import Any
from src.agent.tools import build_scheduling_tools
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
        timeout=60,
    )

import re


def _sanitize_agent_response(text: str) -> str:
    """Évite les listes interminables, les répétitions et les coupures en plein mot."""
    cleaned = text.strip()
    if not cleaned:
        return cleaned

    seen_signatures: list[str] = []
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

        # Signature simplifiée (mots >= 4 lettres) pour repérer les quasi-doublons
        words = re.findall(r"[a-zàâäéèêëîïôùûüç]{4,}", line.lower())
        sig = " ".join(words[:8])
        if sig and any(sig == prev or (len(sig) > 15 and (sig in prev or prev in sig)) for prev in seen_signatures):
            continue
        if sig:
            seen_signatures.append(sig)

        kept_lines.append(raw_line.rstrip())

    result = "\n".join(kept_lines).strip()

    # Retire la dernière ligne si elle est tronquée (numéro seul, astérisques ouverts, ou sans ponctuation finale)
    lines = [ln for ln in result.splitlines() if ln.strip()]
    if lines:
        last = lines[-1].strip()
        unclosed_md = last.count("**") % 2 == 1
        ends_cleanly = last[-1] in ".!?:»\"')" and not unclosed_md
        if re.match(r"^\d+[\.)]?\s*\*?$", last) or not ends_cleanly:
            if len(lines) > 1:
                result = "\n".join(lines[:-1]).strip()

    return result

def _supply_report(result: ReplanResult, focus: str) -> str:
    """Keep all claims about times and trade-offs tied to CP-SAT outputs."""
    d = result.disruption_summary
    weights = d["objective_weights"]
    operations = ", ".join(map(str, d["changed_job_operations"])) or "aucune"
    rule = ("Opération déjà commencée ou terminée, horaire conservé."
            if d["already_started"] else "La matière conditionne le démarrage de cette seule opération.")
    sections = {
        "rupture": (
            f"**Rupture de matière** à {d['current_time']} min pendant {d['duration']} min. "
            f"Réapprovisionnement à {d['restock_time']} min. Job {d['job_id']}, opération "
            f"{d['operation']} prévue à {d['original_start']} min et replanifiée à {d['new_start']} min. "
            f"{rule} La machine reste disponible pour les autres ordres."
        ),
        "delais": (
            f"**Délais** — Makespan de {result.old_makespan} à {result.new_makespan} min "
            f"({result.makespan_delta:+d} min). Retard cumulé de {d['tardiness_before']} "
            f"à {result.total_tardiness} min. Jobs en retard après recalcul — {d['late_jobs']}."
        ),
        "stabilite": (
            f"**Stabilité** — {len(result.changed_tasks)} opérations déplacées "
            f"({result.nervousness_pct} %), soit {d['total_start_shift']} min de décalage absolu cumulé. "
            f"Opérations déplacées du job {d['job_id']} — {operations}."
        ),
        "arbitrage": (
            f"**Arbitrage** — CP-SAT cherche à minimiser la somme pondérée du makespan "
            f"(× {weights['w_makespan']}), du retard (× {weights['w_tardiness']}) et des "
            f"déplacements (× {weights['w_nervousness']}). Les opérations déjà commencées "
            f"restent fixes. Statut **{result.status}**."
        ),
    }
    first = sections.pop(focus.strip().lower() if focus.strip().lower() in sections else "rupture")
    return "\n\n".join([first, *sections.values()])


def explain_replan(
  replan: ReplanResult,
    user_question: str = "",
    baseline: ScheduleResult | None = None,
    instance: dict | None = None,
    max_tool_rounds: int = 4,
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

    supply = replan.disruption_summary.get("event_type") == "supply_delay"
    if supply:
        system_prompt = (
            "Choisis la rubrique à présenter en premier pour cette rupture de matière. "
            "Réponds par un seul mot parmi rupture, delais, stabilite, arbitrage. "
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

    if supply:
        response = llm_with_tools.invoke(messages, options={"num_predict": 100})
        report = _supply_report(replan, str(response.content))
        if max_tool_rounds > 0:
            for call in response.tool_calls:
                tool = tool_map.get(call["name"])
                if tool is not None:
                    try:
                        details = json.loads(tool.invoke(call["args"]))
                    except (ValueError, TypeError):
                        continue
                    report += (f"\n\n**Détail de l’outil {tool.name}**\n\n```json\n"
                               + json.dumps(details, ensure_ascii=False, indent=2) + "\n```")
        return report

    response: AIMessage | Any = llm_with_tools.invoke(messages)
    rounds = 0

    while getattr(response, "tool_calls", None) and rounds < max_tool_rounds:
        messages.append(response)
        for tc in response.tool_calls:
            tool_name = tc.get("name", "")
            tool_args = tc.get("args", {}) or {}
            tool_id = tc.get("id", tool_name)

            selected_tool = tool_map.get(tool_name)
            if selected_tool is None:
                tool_output = json.dumps({"error": f"Unknown tool: {tool_name}"})
            else:
                try:
                    tool_output = selected_tool.invoke(tool_args)
                except Exception as exc:
                    tool_output = json.dumps({"error": str(exc)})

            messages.append(
                ToolMessage(
                    content=str(tool_output),
                    tool_call_id=tool_id,
                )
            )

        rounds += 1
        response = llm_with_tools.invoke(messages)

    return str(getattr(response, "content", response))
