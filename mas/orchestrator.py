"""
Orchestrator Agent: coordinates the MAS workflow.

The orchestrator:
1. Dispatches tasks to specialized agents
2. Manages the reflection/debate loop with the Evaluator
3. Tracks overall pipeline state and agent communication
4. Produces final output artifacts
"""
import os
import json
from datetime import datetime

from mas.message_bus import Message, MessageBus
from mas.agents.trace_analyzer import TraceAnalyzerAgent
from mas.agents.gap_detector import GapDetectorAgent
from mas.agents.nudge_generator import NudgeGeneratorAgent
from mas.agents.evaluator import EvaluatorAgent
from config import INPUT_DIR, OUTPUT_DIR, MAX_REFLECTION_ROUNDS


class Orchestrator:
    def __init__(self, mode="legacy", output_dir=None):
        if mode not in {"legacy", "optimized"}:
            raise ValueError("mode must be 'legacy' or 'optimized'")
        self.mode = mode
        self.output_dir = output_dir or OUTPUT_DIR
        self.run_id = f"{mode}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        self.bus = MessageBus()
        self.memory = {}
        self.trace_analyzer = TraceAnalyzerAgent(self.bus, self.memory)
        self.gap_detector = GapDetectorAgent(self.bus, self.memory)
        self.nudge_generator = NudgeGeneratorAgent(self.bus, self.memory)
        self.evaluator = EvaluatorAgent(self.bus, self.memory)

    def run(self, input_dir=None):
        if input_dir is None:
            input_dir = INPUT_DIR

        print("=" * 60)
        print(f"MAS Agentic Tutor — Orchestrated Pipeline ({self.mode})")
        print("=" * 60)

        # ============================================================
        # Phase 1: Trace Analysis
        # ============================================================
        print("\n[Phase 1] TraceAnalyzer Agent")
        print("-" * 40)
        self._dispatch("TraceAnalyzer", "trace_analysis", "raw_trace")
        student_index = self.trace_analyzer.run(input_dir)
        self._commit_state("student_index", student_index, "TraceAnalyzer")
        self._save("01_student_index.json", student_index)
        print(f"  Student: {student_index['student_profile']['student_id']}")
        print(f"  Topics: {len(student_index['topics'])}")

        # ============================================================
        # Phase 2: Gap Detection (with reflection loop)
        # ============================================================
        print(f"\n[Phase 2] GapDetector Agent (max {MAX_REFLECTION_ROUNDS} reflection rounds)")
        print("-" * 40)
        self._dispatch("GapDetector", "gap_detection", "student_index")
        gap_result = self.gap_detector.run()
        self._commit_state("gap_result", gap_result, "GapDetector")
        rule_gap_count = len(gap_result["rule_based_gaps"])
        print(f"  Rule-based gaps: {rule_gap_count}")

        # Reflection loop: Evaluator reviews GapDetector output
        for round_num in range(1, MAX_REFLECTION_ROUNDS + 1):
            print(f"\n  [Reflection Round {round_num}] Evaluator reviews gap detection...")
            self._dispatch("Evaluator", "gap_quality_gate", "gap_result", attempt=round_num)
            eval_result = self.evaluator.evaluate_gaps()
            self._commit_state("gap_evaluation", eval_result, "Evaluator", attempt=round_num)
            score = eval_result.get("score", 0)
            approved = eval_result.get("approved", False)
            print(f"    Score: {score}/10 | Approved: {approved}")
            if approved or score >= 7:
                print(f"    Gap detection passed evaluation.")
                break
            feedback = eval_result.get("feedback", "")
            print(f"    Feedback: {feedback[:100]}...")
            print(f"    Requesting GapDetector to refine...")
            self._dispatch("GapDetector", "gap_refinement", "gap_evaluation", attempt=round_num + 1)
            gap_result = self.gap_detector.run_with_feedback(feedback)
            self._commit_state("gap_result", gap_result, "GapDetector", attempt=round_num + 1)

        self._save("02_gap_analysis.json", {
            "rule_based_gaps": gap_result["rule_based_gaps"],
            "gap_report": gap_result["gap_report"],
            "gap_evaluation": self.memory.get("gap_evaluation"),
            "reflection_rounds": round_num,
        })
        print(f"  Final confirmed gaps: {len(gap_result['gap_report'].get('confirmed_gaps', []))}")

        # ============================================================
        # Phase 3: Nudge Generation (with reflection loop)
        # ============================================================
        print(f"\n[Phase 3] NudgeGenerator Agent (max {MAX_REFLECTION_ROUNDS} reflection rounds)")
        print("-" * 40)
        confirmed_only = self.mode == "optimized"
        payload_ref = "confirmed_gaps" if confirmed_only else "rule_based_gaps"
        self._dispatch("NudgeGenerator", "nudge_generation", payload_ref)
        nudge_result = self.nudge_generator.run(confirmed_only=confirmed_only)
        self._commit_state("nudge_result", nudge_result, "NudgeGenerator")
        print(f"  Questions selected for {len(nudge_result['selected_questions'])} gaps")

        for round_num in range(1, MAX_REFLECTION_ROUNDS + 1):
            print(f"\n  [Reflection Round {round_num}] Evaluator reviews nudges...")
            self._dispatch("Evaluator", "nudge_quality_gate", "nudge_result", attempt=round_num)
            eval_result = self.evaluator.evaluate_nudges()
            self._commit_state("nudge_evaluation", eval_result, "Evaluator", attempt=round_num)
            score = eval_result.get("score", 0)
            approved = eval_result.get("approved", False)
            print(f"    Score: {score}/10 | Approved: {approved}")
            if approved or score >= 7:
                print(f"    Nudge generation passed evaluation.")
                break
            feedback = eval_result.get("feedback", "")
            print(f"    Feedback: {feedback[:100]}...")
            print(f"    Requesting NudgeGenerator to refine...")
            self._dispatch("NudgeGenerator", "nudge_refinement", "nudge_evaluation", attempt=round_num + 1)
            nudge_result = self.nudge_generator.run_with_feedback(feedback, confirmed_only=confirmed_only)
            self._commit_state("nudge_result", nudge_result, "NudgeGenerator", attempt=round_num + 1)

        self._save("03_nudges.json", {
            "nudges": nudge_result["nudges"],
            "selected_questions": nudge_result["selected_questions"],
            "nudge_evaluation": self.memory.get("nudge_evaluation"),
            "reflection_rounds": round_num,
        })

        # ============================================================
        # Phase 4: Final Output & Summary
        # ============================================================
        print(f"\n[Phase 4] Finalization")
        print("-" * 40)
        message_log = self.bus.get_log()
        self._save("00_agent_communication_log.json", message_log)

        # MAS execution summary
        summary = {
            "run_id": self.run_id,
            "mode": self.mode,
            "total_messages": len(message_log),
            "agents": ["TraceAnalyzer", "GapDetector", "NudgeGenerator", "Evaluator"],
            "pipeline_phases": ["trace_analysis", "gap_detection", "nudge_generation"],
            "reflection_enabled": True,
            "max_reflection_rounds": MAX_REFLECTION_ROUNDS,
            "star_topology_enforced": self.mode == "optimized",
            "nudge_selection_source": "confirmed_gaps" if confirmed_only else "rule_based_gaps",
            "gap_evaluation": self.memory.get("gap_evaluation"),
            "nudge_evaluation": self.memory.get("nudge_evaluation"),
        }
        self._save("04_mas_summary.json", summary)

        print(f"  Agent messages exchanged: {len(message_log)}")
        print(f"  Output saved to: {self.output_dir}")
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

    def _save(self, filename, data):
        os.makedirs(self.output_dir, exist_ok=True)
        filepath = os.path.join(self.output_dir, filename)
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, default=str)

    def _dispatch(self, agent, task_type, payload_ref, attempt=1):
        if self.mode != "optimized":
            return
        self.bus.publish(Message(
            sender="HubOrchestrator",
            topic=f"to.{agent}",
            payload={
                "status": "dispatched",
                "task_type": task_type,
                "payload_ref": payload_ref,
            },
            msg_type="task.dispatch",
            run_id=self.run_id,
            task_id=f"{task_type}_{attempt}",
            correlation_id=task_type,
            attempt=attempt,
            schema_version="v1",
        ))

    def _commit_state(self, key, value, producer, attempt=1):
        self.memory[key] = value
        if self.mode != "optimized":
            return
        self.bus.publish(Message(
            sender="HubOrchestrator",
            topic="hub.state",
            payload={
                "status": "state_committed",
                "key": key,
                "producer": producer,
            },
            msg_type="state.commit",
            run_id=self.run_id,
            task_id=f"commit_{key}_{attempt}",
            correlation_id=key,
            attempt=attempt,
            schema_version="v1",
        ))
