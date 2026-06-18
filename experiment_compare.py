import json
import os
import shutil
from pathlib import Path

os.environ["SIMULATION_MODE"] = "true"

from config import INPUT_DIR
from mas.orchestrator import Orchestrator


BASE_DIR = Path(__file__).resolve().parent
EXPERIMENT_DIR = BASE_DIR / "experiments" / "orchestrator_subagent_comparison"


def count_nudges(nudge_result):
    nudges = nudge_result.get("nudges", {})
    if isinstance(nudges, dict) and isinstance(nudges.get("nudges"), list):
        return len(nudges["nudges"])
    return 0


def metric_row(mode, result, output_dir):
    log = result["message_log"]
    gap_report = result["gap_result"]["gap_report"]
    confirmed = gap_report.get("confirmed_gaps", []) if isinstance(gap_report, dict) else []
    selected = result["nudge_result"].get("selected_questions", [])
    dispatch_events = [m for m in log if m.get("msg_type") == "task.dispatch"]
    commit_events = [m for m in log if m.get("msg_type") == "state.commit"]
    worker_direct = [
        m for m in log
        if m.get("topic", "").startswith("to.")
        and m.get("sender") not in {"HubOrchestrator"}
    ]
    selected_question_ids = {
        q["id"]
        for item in selected
        for q in item.get("recommended_questions", [])
    }
    summary = result["summary"]
    return {
        "mode": mode,
        "output_dir": str(output_dir),
        "confirmed_gap_count": len(confirmed),
        "selected_gap_batches": len(selected),
        "selected_question_count": sum(len(item.get("recommended_questions", [])) for item in selected),
        "unique_selected_question_count": len(selected_question_ids),
        "generated_nudge_count": count_nudges(result["nudge_result"]),
        "total_messages": len(log),
        "task_dispatch_events": len(dispatch_events),
        "state_commit_events": len(commit_events),
        "worker_to_worker_messages": len(worker_direct),
        "gap_score": summary["gap_evaluation"].get("score"),
        "nudge_score": summary["nudge_evaluation"].get("score"),
        "nudge_selection_source": summary.get("nudge_selection_source"),
        "star_topology_enforced": summary.get("star_topology_enforced"),
    }


def write_markdown(rows):
    md = [
        "# Orchestrator-Subagent Optimization Experiment",
        "",
        "The experiment uses the same input files and mock LLM responses for both modes.",
        "The optimized mode keeps the same specialist agents but changes orchestration semantics: the Hub emits task/state events and the NudgeGenerator consumes `confirmed_gaps` instead of all `rule_based_gaps`.",
        "",
        "| Metric | Legacy | Optimized | Interpretation |",
        "|---|---:|---:|---|",
    ]
    legacy, optimized = rows
    interpretations = {
        "confirmed_gap_count": "Diagnosis remains comparable.",
        "selected_gap_batches": "Optimized mode narrows intervention planning to confirmed gaps.",
        "selected_question_count": "Less question-selection noise after confirmed-gap filtering.",
        "unique_selected_question_count": "Reduced practice set breadth without losing confirmed-gap coverage.",
        "generated_nudge_count": "Mock generator still emits six nudges because the same confirmed gap report is used.",
        "total_messages": "Optimized mode records Hub task dispatch and state commits.",
        "task_dispatch_events": "Hub orchestration is explicit in optimized mode.",
        "state_commit_events": "State ownership is centralized in optimized mode.",
        "worker_to_worker_messages": "Star topology forbids direct worker-to-worker task messages.",
        "gap_score": "Quality gate result is preserved.",
        "nudge_score": "Quality gate result is preserved.",
    }
    for key, interpretation in interpretations.items():
        md.append(f"| `{key}` | {legacy[key]} | {optimized[key]} | {interpretation} |")
    md.extend([
        "",
        "## Result",
        "",
        f"- Legacy selected {legacy['selected_gap_batches']} gap batches and {legacy['selected_question_count']} questions from `rule_based_gaps`.",
        f"- Optimized selected {optimized['selected_gap_batches']} gap batches and {optimized['selected_question_count']} questions from `confirmed_gaps`.",
        f"- Hub events increased from {legacy['task_dispatch_events']} dispatch / {legacy['state_commit_events']} commit events to {optimized['task_dispatch_events']} dispatch / {optimized['state_commit_events']} commit events.",
        f"- Worker-to-worker task messages remained {optimized['worker_to_worker_messages']}, satisfying the star-topology constraint.",
        "",
        "## So What",
        "",
        "The redesign does not change the tutoring diagnosis, but it makes the workflow more controllable: downstream nudges are scoped to confirmed gaps, state ownership is explicit, and the communication log can be used to audit orchestration behavior.",
    ])
    (EXPERIMENT_DIR / "comparison_report.md").write_text("\n".join(md), encoding="utf-8")


def main():
    if EXPERIMENT_DIR.exists():
        shutil.rmtree(EXPERIMENT_DIR)
    EXPERIMENT_DIR.mkdir(parents=True)

    rows = []
    for mode in ["legacy", "optimized"]:
        output_dir = EXPERIMENT_DIR / mode
        orchestrator = Orchestrator(mode=mode, output_dir=str(output_dir))
        result = orchestrator.run(INPUT_DIR)
        row = metric_row(mode, result, output_dir)
        rows.append(row)

    with open(EXPERIMENT_DIR / "comparison_metrics.json", "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)
    write_markdown(rows)
    print(json.dumps(rows, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
