"""
Gap Detector Agent: identifies knowledge gaps using rule-based analysis and LLM refinement.

Responsibilities:
- Rule-based gap detection (low accuracy, high hint usage, stale topics, etc.)
- Cross-topic behavioral pattern analysis
- LLM-powered gap refinement and prioritization
"""
import os
import json

from mas.base_agent import BaseAgent
from mas.schema_gate import validate_json_parseable, validate_gap_report, SchemaViolation
from utils import load_prompt, call_llm


PROMPTS_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "prompts")


class GapDetectorAgent(BaseAgent):
    ACCURACY_THRESHOLD = 0.5
    HINT_RATE_THRESHOLD = 0.4
    SELF_RATING_LOW = 2.5
    STALE_DAYS = 10
    MIN_EXERCISES = 2

    def __init__(self, message_bus, shared_memory):
        super().__init__(
            name="GapDetector",
            role="Detects knowledge gaps through rule-based analysis and LLM refinement",
            message_bus=message_bus,
            shared_memory=shared_memory,
        )

    def handle_message(self, msg):
        payload = msg.get("payload", {}) if isinstance(msg, dict) else {}
        action = payload.get("type")
        if action == "evaluation_result" and not payload.get("approved", True):
            feedback = payload.get("feedback", "")
            if feedback:
                self.run_with_feedback(feedback)

    def run(self):
        self.send("system.log", {"status": "started", "stage": "GapDetector"})
        student_index = self.read_memory("student_index")
        if not student_index:
            self.send("system.log", {"status": "error", "stage": "GapDetector",
                                      "error": "No student_index in shared memory"})
            return None

        # Step 1: Rule-based gap detection
        rule_gaps = self._rule_based_analysis(student_index)
        self.send("system.log", {"status": "rule_gaps_found", "stage": "GapDetector",
                                  "count": len(rule_gaps)})

        # Step 2: LLM-powered gap refinement
        gap_report = self._llm_gap_analysis(student_index, rule_gaps)
        self.send("system.log", {"status": "llm_gap_done", "stage": "GapDetector"})

        result = {
            "rule_based_gaps": rule_gaps,
            "gap_report": gap_report,
            "student_index": student_index,
        }
        self.write_memory("gap_result", result)
        self.send("system.log", {"status": "completed", "stage": "GapDetector"})
        return result

    def _rule_based_analysis(self, student_index):
        topics = student_index["topics"]
        gaps = []
        for tag, stats in topics.items():
            flags = []
            if stats["total_exercises"] >= self.MIN_EXERCISES:
                if stats["accuracy"] < self.ACCURACY_THRESHOLD:
                    flags.append({
                        "type": "weak_accuracy",
                        "detail": f"Accuracy {stats['accuracy']:.0%} (threshold {self.ACCURACY_THRESHOLD:.0%})",
                        "severity": "high" if stats["accuracy"] < 0.3 else "medium",
                    })
            if stats["hint_usage_rate"] >= self.HINT_RATE_THRESHOLD:
                flags.append({
                    "type": "high_hint_usage",
                    "detail": f"Hint rate {stats['hint_usage_rate']:.0%}",
                    "severity": "medium",
                })
            if 0 < stats["self_rated_understanding"] < self.SELF_RATING_LOW:
                flags.append({
                    "type": "low_self_rating",
                    "detail": f"Self-rated {stats['self_rated_understanding']}/5",
                    "severity": "medium",
                })
            if stats["days_since_last_activity"] is not None and stats["days_since_last_activity"] >= self.STALE_DAYS:
                flags.append({
                    "type": "stale_knowledge",
                    "detail": f"Last activity {stats['days_since_last_activity']} days ago",
                    "severity": "low",
                })
            if stats["total_exercises"] == 0:
                flags.append({"type": "avoided_topic", "detail": "No exercises attempted", "severity": "medium"})
            for err in stats["unresolved_errors"]:
                if err["repeat_count"] >= 2:
                    flags.append({
                        "type": "repeated_unresolved_error",
                        "detail": f"{err['specific_issue']} (x{err['repeat_count']})",
                        "severity": "high",
                    })
            if stats["accuracy"] < 0.5 and stats["self_rated_understanding"] >= 4 and stats["total_exercises"] >= 2:
                flags.append({
                    "type": "overconfident",
                    "detail": f"Rated {stats['self_rated_understanding']}/5 but accuracy {stats['accuracy']:.0%}",
                    "severity": "high",
                })
            if flags:
                gaps.append({"topic": tag, "flags": flags, "stats": stats})
        severity_order = {"high": 0, "medium": 1, "low": 2}
        gaps.sort(key=lambda g: min(severity_order.get(f["severity"], 99) for f in g["flags"]))
        return gaps

    def _llm_gap_analysis(self, student_index, rule_gaps):
        try:
            system_prompt = load_prompt("gap_detection.txt", PROMPTS_DIR)
            user_prompt = self._build_llm_input(student_index, rule_gaps)
            llm_result = call_llm(system_prompt, user_prompt)
            parsed = validate_json_parseable(llm_result, self.name)
            validated = validate_gap_report(parsed, self.name)
            return validated
        except SchemaViolation as e:
            self.send("system.log", {
                "status": "schema_violation", "stage": self.name,
                "violations": e.violations,
            })
            return {"schema_violation": True, "violations": e.violations, "raw": llm_result}
        except Exception as e:
            return {"error": str(e)}

    def _build_llm_input(self, student_index, rule_gaps):
        lines = ["=== Rule-Based Gaps ==="]
        for gap in rule_gaps:
            lines.append(f"\n[{gap['topic']}]")
            for flag in gap["flags"]:
                lines.append(f"  - [{flag['severity']}] {flag['type']}: {flag['detail']}")
        patterns = self.read_memory("behavioral_patterns", [])
        if patterns:
            lines.append("\n=== Behavioral Patterns ===")
            for p in patterns:
                lines.append(f"  - [{p['severity']}] {p['pattern_type']}: {p['description']}")
        return "\n".join(lines)

    def run_with_feedback(self, evaluator_feedback):
        """Re-run gap analysis incorporating evaluator feedback."""
        self.send("system.log", {"status": "refining_with_feedback", "stage": "GapDetector"})
        student_index = self.read_memory("student_index")
        rule_gaps = self._rule_based_analysis(student_index)
        gap_report = self._llm_gap_analysis_with_feedback(student_index, rule_gaps, evaluator_feedback)
        result = {"rule_based_gaps": rule_gaps, "gap_report": gap_report, "student_index": student_index}
        self.write_memory("gap_result", result)
        self.send("system.log", {"status": "refinement_completed", "stage": "GapDetector"})
        return result

    def _llm_gap_analysis_with_feedback(self, student_index, rule_gaps, feedback):
        try:
            system_prompt = load_prompt("gap_detection.txt", PROMPTS_DIR)
            base_input = self._build_llm_input(student_index, rule_gaps)
            user_prompt = base_input + f"\n\n=== Evaluator Feedback (please address) ===\n{feedback}"
            llm_result = call_llm(system_prompt, user_prompt)
            parsed = validate_json_parseable(llm_result, self.name)
            validated = validate_gap_report(parsed, self.name)
            return validated
        except SchemaViolation as e:
            self.send("system.log", {
                "status": "schema_violation", "stage": self.name,
                "violations": e.violations,
            })
            return {"schema_violation": True, "violations": e.violations, "raw": llm_result}
        except Exception as e:
            return {"error": str(e)}
