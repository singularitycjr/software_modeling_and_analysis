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
from utils import load_prompt, call_llm
from config import EFFECTIVENESS_DELTA_PP, STALE_DAYS as STALE_IMPROVEMENT_DAYS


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
        pass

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
        # Task 3: longitudinal context for the regression / stale-improvement / persistent rules.
        memory_agent = self.read_memory("__memory_agent__")
        delta = memory_agent.stm.delta if (memory_agent and memory_agent.stm) else {}
        prev_index = memory_agent.ltm_data.get("last_student_index", {}) if memory_agent else {}
        persistent_patterns = [p for p in (memory_agent.ltm_data.get("error_patterns", []) if memory_agent else [])
                               if p.get("status") == "persistent"]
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
            # --- Task 3 longitudinal rules (meaningful only when memory is active) ---
            if delta and not delta.get("first_session"):
                prev = prev_index.get(tag, {})
                if prev:
                    d_pp = (stats["accuracy"] - prev.get("accuracy", stats["accuracy"])) * 100
                    if d_pp <= -EFFECTIVENESS_DELTA_PP:
                        flags.append({
                            "type": "regression",
                            "detail": f"Accuracy dropped {d_pp:+.0f}pp since last session "
                                      f"({prev.get('accuracy', 0):.0%} -> {stats['accuracy']:.0%})",
                            "severity": "high",
                        })
                if (stats.get("days_since_last_activity") is not None
                        and stats["days_since_last_activity"] >= STALE_IMPROVEMENT_DAYS
                        and prev.get("accuracy", 1.0) < self.ACCURACY_THRESHOLD):
                    flags.append({
                        "type": "stale_improvement",
                        "detail": f"Was weak ({prev.get('accuracy', 0):.0%}), untouched "
                                  f"for {stats['days_since_last_activity']} days",
                        "severity": "medium",
                    })
            for pat in persistent_patterns:
                related = set(pat.get("related_topics") or [])
                if tag in related or tag in pat.get("description", ""):
                    flags.append({
                        "type": "persistent_pattern",
                        "detail": f"Recurring misconception ({pat.get('occurrence_count', 0)} sessions): "
                                  f"{pat.get('description', '')[:60]}",
                        "severity": "high",
                    })
                    break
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
            try:
                return json.loads(llm_result)
            except json.JSONDecodeError:
                return {"raw_llm_output": llm_result}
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
            lines.append("\n=== Behavioral Patterns (this session) ===")
            for p in patterns:
                lines.append(f"  - [{p['severity']}] {p['pattern_type']}: {p['description']}")
        # Task 3: cross-session error-pattern history + delta from LTM.
        memory_agent = self.read_memory("__memory_agent__")
        if memory_agent:
            ctx = memory_agent.get_context_for("GapDetector")
            if ctx:
                lines.append("\n" + ctx)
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
            try:
                return json.loads(llm_result)
            except json.JSONDecodeError:
                return {"raw_llm_output": llm_result}
        except Exception as e:
            return {"error": str(e)}
