"""
Evaluator Agent: reviews outputs from other agents and provides feedback.

This is the key MAS component — it enables the reflection/debate loop.
It evaluates gap detection quality, nudge relevance, and can request regeneration.

Improvements over the original design (§2.3.1):
- Schema gate on the Evaluator's own LLM output
- Deterministic assertion checks that de-correlate from the LLM's blind spots
- Publishes critique to targeted agent topics for real coordination
"""
import os
import json

from mas.base_agent import BaseAgent
from mas.schema_gate import validate_json_parseable, validate_evaluation, SchemaViolation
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
        payload = msg.get("payload", {}) if isinstance(msg, dict) else {}
        action = payload.get("action")
        if action == "evaluate_gaps":
            result = self.evaluate_gaps()
            self.send("to.Orchestrator", {"type": "gap_evaluation_result", "result": result})
        elif action == "evaluate_nudges":
            result = self.evaluate_nudges()
            self.send("to.Orchestrator", {"type": "nudge_evaluation_result", "result": result})

    def _run_assertion_checks_on_gaps(self, gap_result, student_index):
        """Deterministic assertions that the LLM evaluator cannot see.

        Returns a list of assertion failures; an empty list means all pass.
        This de-correlates from the LLM's biases (§2.2.3 / §2.3.1).
        """
        failures = []
        gap_report = gap_result.get("gap_report", {})

        if gap_report.get("schema_violation"):
            failures.append("Gap report failed schema gate — output is off-contract")
            return failures

        confirmed_topics = set()
        if isinstance(gap_report, dict) and "confirmed_gaps" in gap_report:
            confirmed_topics = {g.get("topic", "") for g in gap_report["confirmed_gaps"]}

        topics = student_index.get("topics", {})
        for tag, stats in topics.items():
            is_overconfident = (
                stats.get("accuracy", 1) < 0.5
                and stats.get("self_rated_understanding", 0) >= 4
                and stats.get("total_exercises", 0) >= 2
            )
            if is_overconfident:
                if not any(tag in t or t in tag for t in confirmed_topics):
                    failures.append(
                        f"Overconfidence flag on '{tag}' (accuracy={stats['accuracy']:.0%}, "
                        f"self-rated={stats['self_rated_understanding']}/5) not surfaced in confirmed gaps"
                    )

            has_repeated_unresolved = any(
                e.get("repeat_count", 0) >= 2 for e in stats.get("unresolved_errors", [])
            )
            if has_repeated_unresolved and stats.get("total_exercises", 0) >= 2:
                if not any(tag in t or t in tag for t in confirmed_topics):
                    failures.append(
                        f"Repeated unresolved error on '{tag}' not surfaced in confirmed gaps"
                    )

        return failures

    def _run_assertion_checks_on_nudges(self, nudge_result, gap_result):
        """Deterministic assertions on nudge output."""
        failures = []
        nudges_data = nudge_result.get("nudges", {})

        if nudges_data.get("schema_violation"):
            failures.append("Nudge output failed schema gate — output is off-contract")
            return failures

        gap_report = gap_result.get("gap_report", {})
        if isinstance(gap_report, dict) and "confirmed_gaps" in gap_report:
            gap_topics = {g.get("topic", "") for g in gap_report["confirmed_gaps"]}
        else:
            gap_topics = set()

        nudge_list = []
        if isinstance(nudges_data, dict) and "nudges" in nudges_data:
            nudge_list = nudges_data["nudges"]

        nudge_topics = {n.get("gap_topic", "") for n in nudge_list}

        critical_gaps = set()
        if isinstance(gap_report, dict) and "confirmed_gaps" in gap_report:
            for g in gap_report["confirmed_gaps"]:
                if g.get("severity") in ("critical", "high"):
                    critical_gaps.add(g.get("topic", ""))

        for cg in critical_gaps:
            if not any(cg in nt or nt in cg for nt in nudge_topics):
                failures.append(f"Critical/high gap '{cg}' has no corresponding nudge")

        return failures

    def evaluate_gaps(self):
        """Evaluate gap detection quality with schema gate + deterministic assertions."""
        self.send("system.log", {"status": "evaluating_gaps", "stage": "Evaluator"})
        gap_result = self.read_memory("gap_result")
        student_index = self.read_memory("student_index")
        if not gap_result or not student_index:
            return {"score": 0, "feedback": "Missing data for evaluation",
                    "approved": False, "strengths": [], "weaknesses": ["Missing data"]}

        assertion_failures = self._run_assertion_checks_on_gaps(gap_result, student_index)

        if gap_result.get("gap_report", {}).get("schema_violation"):
            evaluation = {
                "score": 0, "approved": False,
                "strengths": [],
                "weaknesses": ["Output failed schema gate"],
                "feedback": "Gap report is off-contract. " + "; ".join(
                    gap_result["gap_report"].get("violations", [])
                ),
                "assertion_failures": assertion_failures,
            }
        else:
            try:
                system_prompt = load_prompt("evaluation.txt", PROMPTS_DIR)
                user_prompt = self._build_gap_eval_input(gap_result, student_index)
                llm_result = call_llm(system_prompt, user_prompt)
                parsed = validate_json_parseable(llm_result, self.name)
                evaluation = validate_evaluation(parsed, self.name)
            except SchemaViolation:
                evaluation = {"score": 5, "approved": False,
                              "strengths": [], "weaknesses": ["Evaluator LLM output off-contract"],
                              "feedback": "Evaluator's own output failed schema gate; treating as unapproved."}
            except Exception as e:
                evaluation = {"score": 0, "approved": False,
                              "strengths": [], "weaknesses": [str(e)],
                              "feedback": str(e)}

            if assertion_failures:
                evaluation["assertion_failures"] = assertion_failures
                penalty = min(len(assertion_failures) * 2, evaluation.get("score", 0))
                evaluation["score"] = max(0, evaluation["score"] - penalty)
                evaluation["approved"] = evaluation["score"] >= 7
                evaluation["weaknesses"] = evaluation.get("weaknesses", []) + assertion_failures
                evaluation["feedback"] = (
                    evaluation.get("feedback", "") +
                    " [Assertion failures]: " + "; ".join(assertion_failures)
                )

        self.write_memory("gap_evaluation", evaluation)
        self.send("system.log", {
            "status": "gap_evaluation_done", "stage": "Evaluator",
            "score": evaluation.get("score", 0),
            "approved": evaluation.get("approved", False),
            "assertion_failures": assertion_failures,
        })
        self.send("to.GapDetector", {
            "type": "evaluation_result",
            "score": evaluation.get("score", 0),
            "approved": evaluation.get("approved", False),
            "feedback": evaluation.get("feedback", ""),
        })
        return evaluation

    def evaluate_nudges(self):
        """Evaluate nudge quality with schema gate + deterministic assertions."""
        self.send("system.log", {"status": "evaluating_nudges", "stage": "Evaluator"})
        nudge_result = self.read_memory("nudge_result")
        gap_result = self.read_memory("gap_result")
        if not nudge_result or not gap_result:
            return {"score": 0, "feedback": "Missing data for evaluation",
                    "approved": False, "strengths": [], "weaknesses": ["Missing data"]}

        assertion_failures = self._run_assertion_checks_on_nudges(nudge_result, gap_result)

        nudges_data = nudge_result.get("nudges", {})
        if nudges_data.get("schema_violation"):
            evaluation = {
                "score": 0, "approved": False,
                "strengths": [],
                "weaknesses": ["Output failed schema gate"],
                "feedback": "Nudge output is off-contract. " + "; ".join(
                    nudges_data.get("violations", [])
                ),
                "assertion_failures": assertion_failures,
            }
        else:
            try:
                system_prompt = load_prompt("evaluation.txt", PROMPTS_DIR)
                user_prompt = self._build_nudge_eval_input(nudge_result, gap_result)
                llm_result = call_llm(system_prompt, user_prompt)
                parsed = validate_json_parseable(llm_result, self.name)
                evaluation = validate_evaluation(parsed, self.name)
            except SchemaViolation:
                evaluation = {"score": 5, "approved": False,
                              "strengths": [], "weaknesses": ["Evaluator LLM output off-contract"],
                              "feedback": "Evaluator's own output failed schema gate; treating as unapproved."}
            except Exception as e:
                evaluation = {"score": 0, "approved": False,
                              "strengths": [], "weaknesses": [str(e)],
                              "feedback": str(e)}

            if assertion_failures:
                evaluation["assertion_failures"] = assertion_failures
                penalty = min(len(assertion_failures) * 2, evaluation.get("score", 0))
                evaluation["score"] = max(0, evaluation["score"] - penalty)
                evaluation["approved"] = evaluation["score"] >= 7
                evaluation["weaknesses"] = evaluation.get("weaknesses", []) + assertion_failures
                evaluation["feedback"] = (
                    evaluation.get("feedback", "") +
                    " [Assertion failures]: " + "; ".join(assertion_failures)
                )

        self.write_memory("nudge_evaluation", evaluation)
        self.send("system.log", {
            "status": "nudge_evaluation_done", "stage": "Evaluator",
            "score": evaluation.get("score", 0),
            "approved": evaluation.get("approved", False),
            "assertion_failures": assertion_failures,
        })
        self.send("to.NudgeGenerator", {
            "type": "evaluation_result",
            "score": evaluation.get("score", 0),
            "approved": evaluation.get("approved", False),
            "feedback": evaluation.get("feedback", ""),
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
        return "\n".join(lines)
