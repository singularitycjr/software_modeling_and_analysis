"""
Evaluator Agent: reviews outputs from other agents and provides feedback.

This is the key MAS component — it enables the reflection/debate loop.
It evaluates gap detection quality, nudge relevance, and can request regeneration.
"""
import os
import json

from mas.base_agent import BaseAgent
from utils import load_prompt, call_llm


PROMPTS_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "prompts")


class EvaluatorAgent(BaseAgent):
    def __init__(self, message_bus, shared_memory):
        super().__init__(
            name="Evaluator",
            role="Reviews outputs from other agents and provides quality feedback",
            message_bus=message_bus,
            shared_memory=shared_memory,
        )

    def handle_message(self, msg):
        pass

    def evaluate_gaps(self):
        """Evaluate gap detection quality."""
        self.send("system.log", {"status": "evaluating_gaps", "stage": "Evaluator"})
        gap_result = self.read_memory("gap_result")
        student_index = self.read_memory("student_index")
        if not gap_result or not student_index:
            return {"score": 0, "feedback": "Missing data for evaluation", "approved": False}

        try:
            system_prompt = load_prompt("evaluation.txt", PROMPTS_DIR)
            user_prompt = self._build_gap_eval_input(gap_result, student_index)
            llm_result = call_llm(system_prompt, user_prompt)
            try:
                evaluation = json.loads(llm_result)
            except json.JSONDecodeError:
                evaluation = {"raw": llm_result, "score": 5, "approved": False}
        except Exception as e:
            evaluation = {"score": 0, "feedback": str(e), "approved": False}

        self.write_memory("gap_evaluation", evaluation)
        self.send("system.log", {
            "status": "gap_evaluation_done", "stage": "Evaluator",
            "score": evaluation.get("score", 0),
            "approved": evaluation.get("approved", False),
        })
        return evaluation

    def evaluate_nudges(self):
        """Evaluate nudge quality."""
        self.send("system.log", {"status": "evaluating_nudges", "stage": "Evaluator"})
        nudge_result = self.read_memory("nudge_result")
        gap_result = self.read_memory("gap_result")
        if not nudge_result or not gap_result:
            return {"score": 0, "feedback": "Missing data for evaluation", "approved": False}

        try:
            system_prompt = load_prompt("evaluation.txt", PROMPTS_DIR)
            user_prompt = self._build_nudge_eval_input(nudge_result, gap_result)
            llm_result = call_llm(system_prompt, user_prompt)
            try:
                evaluation = json.loads(llm_result)
            except json.JSONDecodeError:
                evaluation = {"raw": llm_result, "score": 5, "approved": False}
        except Exception as e:
            evaluation = {"score": 0, "feedback": str(e), "approved": False}

        self.write_memory("nudge_evaluation", evaluation)
        self.send("system.log", {
            "status": "nudge_evaluation_done", "stage": "Evaluator",
            "score": evaluation.get("score", 0),
            "approved": evaluation.get("approved", False),
        })
        return evaluation

    def _build_gap_eval_input(self, gap_result, student_index):
        lines = ["=== Task: Evaluate Gap Detection Quality ===\n"]
        lines.append("Student topics summary:")
        for tag, stats in student_index["topics"].items():
            lines.append(f"  [{tag}] accuracy={stats['accuracy']:.0%} exercises={stats['total_exercises']} "
                         f"errors={stats['error_count']}")
        lines.append("\nDetected gaps:")
        gap_report = gap_result["gap_report"]
        if isinstance(gap_report, dict) and "confirmed_gaps" in gap_report:
            for g in gap_report["confirmed_gaps"]:
                lines.append(f"  - [{g.get('severity')}] {g.get('topic')}: {g.get('description')}")
        else:
            lines.append(str(gap_report))
        lines.append("\nRule-based gaps:")
        for g in gap_result["rule_based_gaps"]:
            lines.append(f"  - {g['topic']}: {[f['type'] for f in g['flags']]}")
        # Task 3: evaluate against the student's trajectory so progress is acknowledged.
        memory_agent = self.read_memory("__memory_agent__")
        if memory_agent:
            ctx = memory_agent.get_context_for("Evaluator")
            if ctx:
                lines.append("\n" + ctx)
        return "\n".join(lines)

    def _build_nudge_eval_input(self, nudge_result, gap_result):
        lines = ["=== Task: Evaluate Nudge Quality ===\n"]
        lines.append("Gap report:")
        gap_report = gap_result["gap_report"]
        if isinstance(gap_report, dict) and "confirmed_gaps" in gap_report:
            for g in gap_report["confirmed_gaps"]:
                lines.append(f"  - [{g.get('severity')}] {g.get('topic')}: {g.get('description')}")
        lines.append("\nGenerated nudges:")
        nudges = nudge_result.get("nudges", {})
        if isinstance(nudges, dict) and "nudges" in nudges:
            for n in nudges["nudges"]:
                lines.append(f"  [{n.get('gap_topic', '?')}]")
                lines.append(f"    Provocation: {n.get('provocation', '?')}")
                lines.append(f"    Practice: {n.get('practice_nudge', '?')}")
                lines.append(f"    Reflection: {n.get('reflection_nudge', '?')}")
        else:
            lines.append(str(nudges))
        # Task 3: trajectory-aware evaluation (acknowledge improving/persistent gaps).
        memory_agent = self.read_memory("__memory_agent__")
        if memory_agent:
            ctx = memory_agent.get_context_for("Evaluator")
            if ctx:
                lines.append("\n" + ctx)
        return "\n".join(lines)
