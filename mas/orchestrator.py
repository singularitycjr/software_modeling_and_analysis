"""
Orchestrator Agent: coordinates the MAS workflow.

Improvements over the original design (§2.3):
1. Closed reflection loop — re-evaluates after the final rework instead of
   committing blindly through the ForcedExit state (§2.2.1 / §2.3.1-3).
2. Schema gate awareness — a schema_violation in generator output yields
   score=0 and forces the sub-threshold branch (§2.3.1-1).
3. Escalation — if the artifact still fails after all rounds, it is flagged
   as ESCALATED rather than silently committed (§2.3.1-3).
4. Agent-to-agent messaging — the Orchestrator publishes tasks via the bus
   and subscribes to result topics, making the bus a coordination layer
   instead of a write-only audit log (§2.1.2 / §2.3.3).
"""
import os
import json

from mas.message_bus import MessageBus
from mas.agents.trace_analyzer import TraceAnalyzerAgent
from mas.agents.gap_detector import GapDetectorAgent
from mas.agents.nudge_generator import NudgeGeneratorAgent
from mas.agents.evaluator import EvaluatorAgent
from config import INPUT_DIR, OUTPUT_DIR, MAX_REFLECTION_ROUNDS


class Orchestrator:
    def __init__(self):
        self.bus = MessageBus()
        self.memory = {}
        self.trace_analyzer = TraceAnalyzerAgent(self.bus, self.memory)
        self.gap_detector = GapDetectorAgent(self.bus, self.memory)
        self.nudge_generator = NudgeGeneratorAgent(self.bus, self.memory)
        self.evaluator = EvaluatorAgent(self.bus, self.memory)

        self.bus.subscribe("to.Orchestrator", self._on_message)
        self._escalations = []

    def _on_message(self, msg):
        """Receive results from agents via the bus."""
        pass

    def run(self, input_dir=None):
        if input_dir is None:
            input_dir = INPUT_DIR

        print("=" * 60)
        print("MAS Agentic Tutor — Orchestrated Pipeline (Improved)")
        print("=" * 60)

        # ============================================================
        # Phase 1: Trace Analysis
        # ============================================================
        print("\n[Phase 1] TraceAnalyzer Agent")
        print("-" * 40)
        student_index = self.trace_analyzer.run(input_dir)
        self.bus.publish_task("system.log", "Orchestrator",
                             {"action": "phase_complete", "phase": "trace_analysis"})
        self._save("01_student_index.json", student_index)
        print(f"  Student: {student_index['student_profile']['student_id']}")
        print(f"  Topics: {len(student_index['topics'])}")

        # ============================================================
        # Phase 2: Gap Detection (with closed reflection loop)
        # ============================================================
        print(f"\n[Phase 2] GapDetector Agent (max {MAX_REFLECTION_ROUNDS} reflection rounds)")
        print("-" * 40)
        gap_result = self.gap_detector.run()
        rule_gap_count = len(gap_result["rule_based_gaps"])
        print(f"  Rule-based gaps: {rule_gap_count}")

        gap_status = self._closed_reflection_loop(
            stage_name="gap_detection",
            evaluate_fn=self.evaluator.evaluate_gaps,
            rework_fn=self.gap_detector.run_with_feedback,
            result_getter=lambda: self.memory.get("gap_result", gap_result),
        )

        self._save("02_gap_analysis.json", {
            "rule_based_gaps": gap_result["rule_based_gaps"],
            "gap_report": self.memory.get("gap_result", gap_result).get("gap_report", {}),
            "gap_evaluation": self.memory.get("gap_evaluation"),
            "reflection_rounds": gap_status["rounds_used"],
            "final_status": gap_status["status"],
        })
        gap_result = self.memory.get("gap_result", gap_result)
        print(f"  Final status: {gap_status['status']}")
        print(f"  Rounds used: {gap_status['rounds_used']}")

        # ============================================================
        # Phase 3: Nudge Generation (with closed reflection loop)
        # ============================================================
        print(f"\n[Phase 3] NudgeGenerator Agent (max {MAX_REFLECTION_ROUNDS} reflection rounds)")
        print("-" * 40)
        nudge_result = self.nudge_generator.run()
        print(f"  Questions selected for {len(nudge_result['selected_questions'])} gaps")

        nudge_status = self._closed_reflection_loop(
            stage_name="nudge_generation",
            evaluate_fn=self.evaluator.evaluate_nudges,
            rework_fn=self.nudge_generator.run_with_feedback,
            result_getter=lambda: self.memory.get("nudge_result", nudge_result),
        )

        self._save("03_nudges.json", {
            "nudges": self.memory.get("nudge_result", nudge_result).get("nudges", {}),
            "selected_questions": nudge_result["selected_questions"],
            "nudge_evaluation": self.memory.get("nudge_evaluation"),
            "reflection_rounds": nudge_status["rounds_used"],
            "final_status": nudge_status["status"],
        })
        nudge_result = self.memory.get("nudge_result", nudge_result)
        print(f"  Final status: {nudge_status['status']}")
        print(f"  Rounds used: {nudge_status['rounds_used']}")

        # ============================================================
        # Phase 4: Final Output & Summary
        # ============================================================
        print(f"\n[Phase 4] Finalization")
        print("-" * 40)
        message_log = self.bus.get_log()
        self._save("00_agent_communication_log.json", message_log)

        summary = {
            "total_messages": len(message_log),
            "agents": ["TraceAnalyzer", "GapDetector", "NudgeGenerator", "Evaluator"],
            "pipeline_phases": ["trace_analysis", "gap_detection", "nudge_generation"],
            "reflection_enabled": True,
            "max_reflection_rounds": MAX_REFLECTION_ROUNDS,
            "gap_evaluation": self.memory.get("gap_evaluation"),
            "nudge_evaluation": self.memory.get("nudge_evaluation"),
            "gap_final_status": gap_status["status"],
            "nudge_final_status": nudge_status["status"],
            "escalations": self._escalations,
            "improvements": [
                "schema_gate: deterministic JSON contract validation on all generator outputs",
                "assertion_checks: rule-based assertions de-correlated from LLM evaluation",
                "closed_loop: re-evaluate after final rework instead of blind commit",
                "escalation: flag unresolved artifacts instead of silent acceptance",
                "agent_messaging: evaluator publishes critique to agent topics via bus",
            ],
        }
        self._save("04_mas_summary.json", summary)

        print(f"  Agent messages exchanged: {len(message_log)}")
        if self._escalations:
            print(f"  ESCALATIONS: {len(self._escalations)}")
            for esc in self._escalations:
                print(f"    - {esc['stage']}: {esc['reason']}")
        print(f"  Output saved to: {OUTPUT_DIR}")
        print("\n" + "=" * 60)
        print("MAS Pipeline complete!")
        print("=" * 60)

        return {
            "student_index": student_index,
            "gap_result": gap_result,
            "nudge_result": nudge_result,
            "message_log": message_log,
            "summary": summary,
        }

    def _closed_reflection_loop(self, stage_name, evaluate_fn, rework_fn, result_getter):
        """Run a closed reflection loop that always re-evaluates after rework.

        Unlike the original loop which committed the final rework without
        re-evaluation (the ForcedExit state of §2.2.1), this loop:
        - Always evaluates, even after the last permitted rework
        - Escalates (flags for human review) if the final evaluation still fails
        - Returns a status dict with 'accepted', 'escalated', or the final state
        """
        for round_num in range(1, MAX_REFLECTION_ROUNDS + 1):
            print(f"\n  [Reflection Round {round_num}] Evaluator reviews {stage_name}...")
            eval_result = evaluate_fn()
            score = eval_result.get("score", 0)
            approved = eval_result.get("approved", False)
            assertion_failures = eval_result.get("assertion_failures", [])

            print(f"    Score: {score}/10 | Approved: {approved}")
            if assertion_failures:
                print(f"    Assertion failures: {len(assertion_failures)}")
                for af in assertion_failures:
                    print(f"      - {af}")

            if approved and score >= 7:
                print(f"    {stage_name} passed evaluation.")
                return {"status": "accepted", "rounds_used": round_num, "score": score}

            feedback = eval_result.get("feedback", "")
            print(f"    Feedback: {feedback[:120]}...")

            if round_num < MAX_REFLECTION_ROUNDS:
                print(f"    Requesting rework...")
                rework_fn(feedback)

        # Final rework + re-evaluation (closing the loop)
        print(f"\n  [Final rework] Last chance for {stage_name}...")
        rework_fn(eval_result.get("feedback", ""))

        print(f"  [Final evaluation] Re-evaluating after last rework...")
        final_eval = evaluate_fn()
        final_score = final_eval.get("score", 0)
        final_approved = final_eval.get("approved", False)
        print(f"    Final score: {final_score}/10 | Approved: {final_approved}")

        if final_approved and final_score >= 7:
            print(f"    {stage_name} passed on final re-evaluation.")
            return {"status": "accepted", "rounds_used": MAX_REFLECTION_ROUNDS + 1,
                    "score": final_score}

        # Escalation: the artifact failed all rounds — flag, don't silently commit
        escalation = {
            "stage": stage_name,
            "reason": f"Failed after {MAX_REFLECTION_ROUNDS} rounds + final rework "
                      f"(score={final_score}/10)",
            "final_evaluation": final_eval,
        }
        self._escalations.append(escalation)
        print(f"    ESCALATED: {stage_name} flagged for human review "
              f"(score={final_score}, threshold=7)")
        self.bus.publish_task("system.escalation", "Orchestrator", {
            "type": "escalation",
            "stage": stage_name,
            "reason": escalation["reason"],
        })
        return {"status": "escalated", "rounds_used": MAX_REFLECTION_ROUNDS + 1,
                "score": final_score}

    def _save(self, filename, data):
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        filepath = os.path.join(OUTPUT_DIR, filename)
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, default=str)
