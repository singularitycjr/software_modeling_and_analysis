"""
Trace Analyzer Agent: parses learning traces and builds student index.

Responsibilities:
- Load raw JSON data
- Parse notes, exercises, errors into per-topic records
- Build structured student index with statistics
- Optionally call LLM for student summary
"""
import os
import json
from datetime import datetime, timezone
from collections import Counter

from mas.base_agent import BaseAgent
from utils import load_json, load_prompt, call_llm, parse_timestamp


PROMPTS_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "prompts")


class TraceAnalyzerAgent(BaseAgent):
    def __init__(self, message_bus, shared_memory):
        super().__init__(
            name="TraceAnalyzer",
            role="Parses learning traces and builds structured student index",
            message_bus=message_bus,
            shared_memory=shared_memory,
        )

    def handle_message(self, msg):
        pass  # proactive agent, driven by orchestrator

    def run(self, input_dir):
        self.send("system.log", {"status": "started", "stage": "TraceAnalyzer"})

        # Step 1: Load data
        raw_data = self._load_data(input_dir)
        self.write_memory("raw_data_stats", {
            "notes": len(raw_data["notes"]),
            "exercises": len(raw_data["exercise_logs"]),
            "errors": len(raw_data["error_history"]),
        })
        self.send("system.log", {"status": "data_loaded", "stage": "TraceAnalyzer",
                                  "notes": len(raw_data["notes"]),
                                  "exercises": len(raw_data["exercise_logs"]),
                                  "errors": len(raw_data["error_history"])})

        # Step 2: Parse into topic map
        parsed_data = self._parse_traces(raw_data)
        topic_count = len(parsed_data["topic_map"])
        self.send("system.log", {"status": "parsed", "stage": "TraceAnalyzer",
                                  "topics_found": topic_count})

        # Step 3: Build student index (grounded in the session date when memory is active)
        memory_agent = self.read_memory("__memory_agent__")
        session_now = memory_agent.stm.session.get("now") if (memory_agent and memory_agent.stm) else None
        student_index = self._build_index(parsed_data, now=session_now)
        self.write_memory("student_index", student_index)
        self.send("system.log", {"status": "index_built", "stage": "TraceAnalyzer",
                                  "student_id": student_index["student_profile"]["student_id"]})

        # Task 3: compute the delta snapshot now that the index exists, so the
        # LLM summary and every downstream agent can reason about change, not state.
        if memory_agent:
            memory_agent.compute_delta(student_index)

        # Step 4: LLM summary (with fallback)
        try:
            system_prompt = load_prompt("trace_summarize.txt", PROMPTS_DIR)
            user_prompt = self._build_summary_input(student_index)
            summary_text = call_llm(system_prompt, user_prompt)
            try:
                summary = json.loads(summary_text)
            except json.JSONDecodeError:
                summary = {"raw": summary_text}
            student_index["summary"] = summary
            self.send("system.log", {"status": "llm_summary_done", "stage": "TraceAnalyzer"})
        except Exception as e:
            student_index["summary"] = {"error": str(e)}
            self.send("system.log", {"status": "llm_summary_failed", "stage": "TraceAnalyzer",
                                      "error": str(e)})

        # Step 5: Behavioral pattern pre-detection
        patterns = self._detect_patterns(student_index)
        self.write_memory("behavioral_patterns", patterns)
        self.send("system.log", {"status": "patterns_detected", "stage": "TraceAnalyzer",
                                  "pattern_count": len(patterns)})

        self.write_memory("student_index", student_index)
        self.send("system.log", {"status": "completed", "stage": "TraceAnalyzer"})
        return student_index

    def _load_data(self, input_dir):
        questions_path = os.path.join(input_dir, "题库.json")
        trace_path = os.path.join(input_dir, "学习轨迹.json")
        questions = load_json(questions_path)
        trace = load_json(trace_path)
        return {
            "question_bank": questions,
            "student_profile": trace["student_profile"],
            "notes": trace["learning_trace"]["notes"],
            "exercise_logs": trace["learning_trace"]["exercise_logs"],
            "error_history": trace["learning_trace"]["error_history"],
            "session_timestamps": trace["learning_trace"]["session_timestamps"],
        }

    def _parse_traces(self, raw_data):
        notes = raw_data["notes"]
        exercises = raw_data["exercise_logs"]
        errors = raw_data["error_history"]
        topic_map = {}

        for note in notes:
            tag = note["topic_tag"]
            if tag not in topic_map:
                topic_map[tag] = {"tag": tag, "notes": [], "exercises": [], "errors": [],
                                  "first_seen": None, "last_seen": None}
            topic_map[tag]["notes"].append({
                "note_id": note["note_id"], "timestamp": parse_timestamp(note["timestamp"]),
                "content": note["content"], "has_code": note["is_code_snippet_included"],
                "self_rating": note["self_rated_understanding"],
            })

        for ex in exercises:
            tag = ex["topic_tag"]
            if tag not in topic_map:
                topic_map[tag] = {"tag": tag, "notes": [], "exercises": [], "errors": [],
                                  "first_seen": None, "last_seen": None}
            topic_map[tag]["exercises"].append({
                "exercise_id": ex["exercise_id"], "timestamp": parse_timestamp(ex["timestamp"]),
                "difficulty": ex["difficulty_level"], "is_correct": ex["is_correct"],
                "time_spent": ex["time_spent_seconds"], "hint_used": ex["hint_used"],
                "question": ex["question_text"], "student_answer": ex["student_answer"],
                "correct_answer": ex["correct_answer"],
            })

        for err in errors:
            linked_ex = next((e for e in exercises if e["exercise_id"] == err["linked_exercise_id"]), None)
            tag = linked_ex["topic_tag"] if linked_ex else "unknown"
            if tag not in topic_map:
                topic_map[tag] = {"tag": tag, "notes": [], "exercises": [], "errors": [],
                                  "first_seen": None, "last_seen": None}
            topic_map[tag]["errors"].append({
                "error_id": err["error_id"], "timestamp": parse_timestamp(err["timestamp"]),
                "category": err["error_category"], "specific_issue": err["specific_issue"],
                "review_status": err["review_status"], "repeat_count": err["repeated_mistake_count"],
            })

        for tag, info in topic_map.items():
            all_ts = [n["timestamp"] for n in info["notes"]] + \
                     [e["timestamp"] for e in info["exercises"]] + \
                     [er["timestamp"] for er in info["errors"]]
            if all_ts:
                info["first_seen"] = min(all_ts)
                info["last_seen"] = max(all_ts)

        return {
            "student_profile": raw_data["student_profile"],
            "question_bank": raw_data["question_bank"],
            "topic_map": topic_map,
            "sessions": raw_data["session_timestamps"],
        }

    def _build_index(self, parsed_data, now=None):
        topic_map = parsed_data["topic_map"]
        # "now" is grounded in the session date (provided by MemoryAgent) so that
        # days_since_last_activity is meaningful; falls back to wall-clock otherwise.
        if now is None:
            now = datetime.now(timezone.utc)
        elif isinstance(now, str):
            now = parse_timestamp(now)
        index = {"student_profile": parsed_data["student_profile"],
                 "question_bank": parsed_data["question_bank"], "topics": {}, "summary": {}}

        for tag, info in topic_map.items():
            exercises = info["exercises"]
            notes = info["notes"]
            errors = info["errors"]
            total_ex = len(exercises)
            correct_ex = sum(1 for e in exercises if e["is_correct"])
            avg_time = sum(e["time_spent"] for e in exercises) / total_ex if total_ex else 0
            hint_rate = sum(1 for e in exercises if e["hint_used"]) / total_ex if total_ex else 0
            avg_rating = sum(n["self_rating"] for n in notes) / len(notes) if notes else 0
            days_since = (now - info["last_seen"]).days if info["last_seen"] else None
            unresolved = [
                {**e, "timestamp": e["timestamp"].isoformat() if hasattr(e["timestamp"], "isoformat") else e["timestamp"]}
                for e in errors if e["review_status"] == "unresolved"
            ]

            index["topics"][tag] = {
                "total_exercises": total_ex, "correct_count": correct_ex,
                "accuracy": correct_ex / total_ex if total_ex else 0,
                "avg_time_spent": round(avg_time, 1), "hint_usage_rate": round(hint_rate, 2),
                "self_rated_understanding": round(avg_rating, 1), "note_count": len(notes),
                "has_code_snippets": any(n["has_code"] for n in notes),
                "error_count": len(errors),
                "total_error_repeats": sum(e["repeat_count"] for e in errors),
                "unresolved_errors": unresolved,
                "days_since_last_activity": days_since,
            }
        return index

    def _detect_patterns(self, student_index):
        topics = student_index["topics"]
        patterns = []
        error_cat_counter = Counter()
        for tag, stats in topics.items():
            for err in stats.get("unresolved_errors", []):
                error_cat_counter[err["category"]] += 1
        for cat, count in error_cat_counter.most_common():
            if count >= 2:
                patterns.append({
                    "pattern_type": "cross_topic_error_pattern",
                    "description": f"Error category '{cat}' appears in {count} topics",
                    "category": cat, "count": count, "severity": "high",
                })
        # print/return confusion
        pr_issues = []
        for tag, stats in topics.items():
            for err in stats.get("unresolved_errors", []):
                if "print" in err["specific_issue"].lower() and "return" in err["specific_issue"].lower():
                    pr_issues.append(tag)
        if pr_issues:
            patterns.append({
                "pattern_type": "conceptual_confusion",
                "description": f"print/return confusion across: {', '.join(set(pr_issues))}",
                "affected_topics": list(set(pr_issues)), "severity": "high",
            })
        # Passive reader
        profile = student_index["student_profile"]
        if profile.get("learning_style") == "passive_reader":
            notes_count = sum(s["note_count"] for s in topics.values())
            ex_count = sum(s["total_exercises"] for s in topics.values())
            if notes_count > ex_count:
                patterns.append({
                    "pattern_type": "passive_learning",
                    "description": f"More notes ({notes_count}) than exercises ({ex_count})",
                    "severity": "medium",
                })
        return patterns

    def _build_summary_input(self, index):
        lines = [f"Student ID: {index['student_profile']['student_id']}"]
        lines.append(f"Subject: {index['student_profile']['subject']}")
        lines.append(f"Learning Style: {index['student_profile']['learning_style']}")
        lines.append("")
        for tag, stats in index["topics"].items():
            lines.append(f"[{tag}]")
            lines.append(f"  Exercises: {stats['total_exercises']} (correct: {stats['correct_count']}, accuracy: {stats['accuracy']:.0%})")
            lines.append(f"  Avg time: {stats['avg_time_spent']}s, Hint rate: {stats['hint_usage_rate']:.0%}")
            lines.append(f"  Self-rated: {stats['self_rated_understanding']}/5")
            lines.append(f"  Days since last: {stats['days_since_last_activity']}")
            if stats["unresolved_errors"]:
                for err in stats["unresolved_errors"]:
                    lines.append(f"  UNRESOLVED: {err['specific_issue']} (x{err['repeat_count']})")
            lines.append("")
        # Task 3: append longitudinal context (delta + trajectory) when memory is active.
        memory_agent = self.read_memory("__memory_agent__")
        if memory_agent:
            ctx = memory_agent.get_context_for("TraceAnalyzer")
            if ctx:
                lines.append("")
                lines.append(ctx)
        return "\n".join(lines)
