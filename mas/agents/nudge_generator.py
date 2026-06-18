"""
Nudge Generator Agent: creates action-oriented nudges for detected gaps.

Responsibilities:
- Select practice questions matching detected gaps
- Generate provocation, practice, and reflection nudges via LLM
- Accept evaluator feedback and regenerate if needed
"""
import os
import json

from mas.base_agent import BaseAgent
from utils import load_prompt, call_llm


PROMPTS_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "prompts")

TAG_ALIASES = {
    "变量作用域": "作用域与高级函数", "作用域 (Scope)": "作用域与高级函数",
    "For循环与range": "循环结构", "For循环与range综合": "循环结构", "While循环": "循环结构",
    "列表与索引": "列表与元组", "列表推导式": "推导式", "列表推导式 (List Comprehension)": "推导式",
    "列表操作": "列表与元组", "列表操作综合": "列表与元组",
    "字典 (Dictionary)": "字典与集合", "字典访问": "字典与集合",
    "遍历字典": "字典与集合", "字典遍历综合": "字典与集合",
    "函数基础": "函数基础", "函数基础综合": "函数基础",
    "默认参数陷阱": "作用域与高级函数", "默认参数陷阱综合": "作用域与高级函数",
    "变量作用域综合": "作用域与高级函数", "递归": "基础算法与逻辑", "递归综合": "基础算法与逻辑",
    "字符串方法": "字符串操作", "条件判断": "条件判断", "条件判断综合": "条件判断",
    "Return vs Print": "函数基础",
}


class NudgeGeneratorAgent(BaseAgent):
    def __init__(self, message_bus, shared_memory):
        super().__init__(
            name="NudgeGenerator",
            role="Selects questions and generates action-oriented nudges for each gap",
            message_bus=message_bus,
            shared_memory=shared_memory,
        )

    def handle_message(self, msg):
        pass

    def run(self, confirmed_only=False):
        self.send("system.log", {"status": "started", "stage": "NudgeGenerator"})
        gap_result = self.read_memory("gap_result")
        if not gap_result:
            self.send("system.log", {"status": "error", "stage": "NudgeGenerator",
                                      "error": "No gap_result in shared memory"})
            return None

        # Step 1: Select questions
        selected = self._select_questions(gap_result, confirmed_only=confirmed_only)
        self.send("system.log", {"status": "questions_selected", "stage": "NudgeGenerator",
                                  "count": len(selected), "confirmed_only": confirmed_only})

        # Step 2: Generate nudges via LLM
        nudges = self._generate_nudges(gap_result, selected)
        self.send("system.log", {"status": "nudges_generated", "stage": "NudgeGenerator"})

        result = {
            "selected_questions": selected,
            "gap_report": gap_result["gap_report"],
            "nudges": nudges,
            "student_index": gap_result["student_index"],
        }
        self.write_memory("nudge_result", result)
        self.send("system.log", {"status": "completed", "stage": "NudgeGenerator"})
        return result

    def _select_questions(self, gap_result, confirmed_only=False):
        question_bank = gap_result["student_index"]["question_bank"]
        rule_gaps = gap_result["rule_based_gaps"]
        if confirmed_only:
            rule_gaps = self._confirmed_gap_selection_units(gap_result)
        selected = []
        for gap in rule_gaps:
            topic = gap["topic"]
            severities = [f["severity"] for f in gap["flags"]]
            max_sev = "high" if "high" in severities else ("medium" if "medium" in severities else "low")
            bank_tag = TAG_ALIASES.get(topic, topic)
            matching = [q for q in question_bank if q["tag"] == bank_tag]
            if max_sev == "high":
                matching = sorted(matching, key=lambda q: {"Easy": 0, "Medium": 1, "Hard": 2}.get(q["difficulty"], 1))
            else:
                matching = sorted(matching, key=lambda q: {"Medium": 0, "Hard": 1, "Easy": 2}.get(q["difficulty"], 1))
            chosen = matching[:3]
            if chosen:
                selected.append({
                    "gap_topic": topic, "severity": max_sev,
                    "flags": [f["type"] for f in gap["flags"]],
                    "recommended_questions": chosen,
                })
        return selected

    def _confirmed_gap_selection_units(self, gap_result):
        confirmed = gap_result.get("gap_report", {}).get("confirmed_gaps", [])
        rule_gaps = gap_result.get("rule_based_gaps", [])
        units = []
        for gap in confirmed:
            topic = gap.get("topic", "")
            matched_rule = self._find_matching_rule_gap(topic, rule_gaps)
            selection_topic = matched_rule.get("topic", topic)
            severity = gap.get("severity", "medium")
            units.append({
                "topic": selection_topic,
                "confirmed_topic": topic,
                "flags": matched_rule.get("flags", [{
                    "type": gap.get("gap_type", "confirmed_gap"),
                    "severity": severity if severity in {"high", "medium", "low"} else "high",
                }]),
                "stats": matched_rule.get("stats", {}),
            })
        return units

    def _find_matching_rule_gap(self, confirmed_topic, rule_gaps):
        normalized = self._normalize_topic(confirmed_topic)
        for gap in rule_gaps:
            if self._normalize_topic(gap.get("topic", "")) == normalized:
                return gap
        for gap in rule_gaps:
            rule_topic = self._normalize_topic(gap.get("topic", ""))
            if rule_topic and (rule_topic in normalized or normalized in rule_topic):
                return gap
        return {}

    def _normalize_topic(self, topic):
        normalized = (topic or "").replace(" ", "").replace("—", "").replace("-", "").replace("(", "").replace(")", "").lower()
        replacements = {
            "scope": "变量作用域",
            "recursion": "递归",
            "dictionary": "字典",
            "returnvsprint": "函数基础",
            "print/return混淆": "函数基础",
            "函数基础print/return混淆": "函数基础",
        }
        for key, value in replacements.items():
            if key in normalized:
                return value
        return normalized

    def _generate_nudges(self, gap_result, selected_questions):
        try:
            system_prompt = load_prompt("nudge_generation.txt", PROMPTS_DIR)
            user_prompt = self._build_input(gap_result, selected_questions)
            llm_result = call_llm(system_prompt, user_prompt)
            try:
                return json.loads(llm_result)
            except json.JSONDecodeError:
                return {"raw_llm_output": llm_result}
        except Exception as e:
            return {"error": str(e)}

    def _build_input(self, gap_result, selected_questions):
        lines = ["=== Student Context ==="]
        profile = gap_result["student_index"]["student_profile"]
        lines.append(f"Student: {profile['student_id']}")
        lines.append(f"Learning Style: {profile['learning_style']}\n")
        lines.append("=== Gap Report ===")
        gap_report = gap_result["gap_report"]
        if isinstance(gap_report, dict) and "confirmed_gaps" in gap_report:
            for gap in gap_report["confirmed_gaps"]:
                lines.append(f"- [{gap.get('severity', '?')}] {gap.get('topic', '?')}: {gap.get('description', '?')}")
        elif isinstance(gap_report, dict) and "raw_llm_output" in gap_report:
            lines.append(gap_report["raw_llm_output"])
        else:
            lines.append(str(gap_report))
        lines.append("\n=== Selected Practice Questions ===")
        for sq in selected_questions:
            lines.append(f"\n[Gap: {sq['gap_topic']}] (severity: {sq['severity']})")
            for q in sq["recommended_questions"]:
                lines.append(f"  - [{q['id']}] ({q['difficulty']}) {q['description']}")
                lines.append(f"    Concept: {q['expected_concept']}")
        return "\n".join(lines)

    def run_with_feedback(self, evaluator_feedback, confirmed_only=False):
        """Regenerate nudges incorporating evaluator feedback."""
        self.send("system.log", {"status": "refining_with_feedback", "stage": "NudgeGenerator"})
        gap_result = self.read_memory("gap_result")
        selected = self._select_questions(gap_result, confirmed_only=confirmed_only)
        nudges = self._generate_nudges_with_feedback(gap_result, selected, evaluator_feedback)
        result = {
            "selected_questions": selected, "gap_report": gap_result["gap_report"],
            "nudges": nudges, "student_index": gap_result["student_index"],
        }
        self.write_memory("nudge_result", result)
        self.send("system.log", {"status": "refinement_completed", "stage": "NudgeGenerator"})
        return result

    def _generate_nudges_with_feedback(self, gap_result, selected_questions, feedback):
        try:
            system_prompt = load_prompt("nudge_generation.txt", PROMPTS_DIR)
            base_input = self._build_input(gap_result, selected_questions)
            user_prompt = base_input + f"\n\n=== Evaluator Feedback (address these concerns) ===\n{feedback}"
            llm_result = call_llm(system_prompt, user_prompt)
            try:
                return json.loads(llm_result)
            except json.JSONDecodeError:
                return {"raw_llm_output": llm_result}
        except Exception as e:
            return {"error": str(e)}
