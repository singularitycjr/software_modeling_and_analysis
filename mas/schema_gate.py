"""
Schema Gate: deterministic contract validator between generators and the Evaluator.

Rejects malformed output with score=0 instead of silently wrapping it as raw-output.
This turns the dead rework branch (§2.2.2) into live, testable code and removes
the unanalysable states identified in §2.2.3.
"""
import json


GAP_REPORT_SCHEMA = {
    "required_keys": ["confirmed_gaps", "overall_diagnosis", "recommended_focus_order"],
    "confirmed_gap_keys": ["topic", "gap_type", "description", "root_cause", "severity", "evidence"],
    "valid_gap_types": {"knowledge_gap", "skill_gap", "misconception", "stale_knowledge"},
    "valid_severities": {"critical", "high", "medium", "low"},
}

NUDGE_SCHEMA = {
    "required_keys": ["nudges"],
    "nudge_keys": ["gap_topic", "provocation", "practice_nudge", "reflection_nudge", "recommended_question_ids"],
}

EVALUATION_SCHEMA = {
    "required_keys": ["score", "approved", "strengths", "weaknesses", "feedback"],
}


class SchemaViolation(Exception):
    """Raised when an agent output fails the schema gate."""

    def __init__(self, agent_name, violations):
        self.agent_name = agent_name
        self.violations = violations
        super().__init__(f"Schema violation from {agent_name}: {'; '.join(violations)}")


def validate_json_parseable(raw_text, agent_name):
    """First gate: the output must be valid JSON."""
    try:
        return json.loads(raw_text)
    except (json.JSONDecodeError, TypeError) as e:
        raise SchemaViolation(agent_name, [f"Output is not valid JSON: {e}"])


def validate_gap_report(data, agent_name="GapDetector"):
    """Validate gap report against the contract schema."""
    violations = []
    schema = GAP_REPORT_SCHEMA

    if not isinstance(data, dict):
        raise SchemaViolation(agent_name, ["Gap report must be a JSON object"])

    for key in schema["required_keys"]:
        if key not in data:
            violations.append(f"Missing required key: '{key}'")

    if "confirmed_gaps" in data:
        if not isinstance(data["confirmed_gaps"], list):
            violations.append("'confirmed_gaps' must be a list")
        else:
            for i, gap in enumerate(data["confirmed_gaps"]):
                if not isinstance(gap, dict):
                    violations.append(f"confirmed_gaps[{i}] must be a dict")
                    continue
                for key in schema["confirmed_gap_keys"]:
                    if key not in gap:
                        violations.append(f"confirmed_gaps[{i}] missing key: '{key}'")
                if gap.get("severity") and gap["severity"] not in schema["valid_severities"]:
                    violations.append(
                        f"confirmed_gaps[{i}] invalid severity: '{gap['severity']}'"
                    )

    if "recommended_focus_order" in data:
        if not isinstance(data["recommended_focus_order"], list):
            violations.append("'recommended_focus_order' must be a list")

    if violations:
        raise SchemaViolation(agent_name, violations)

    return data


def validate_nudge_report(data, agent_name="NudgeGenerator"):
    """Validate nudge output against the contract schema."""
    violations = []
    schema = NUDGE_SCHEMA

    if not isinstance(data, dict):
        raise SchemaViolation(agent_name, ["Nudge output must be a JSON object"])

    for key in schema["required_keys"]:
        if key not in data:
            violations.append(f"Missing required key: '{key}'")

    if "nudges" in data:
        if not isinstance(data["nudges"], list):
            violations.append("'nudges' must be a list")
        else:
            for i, nudge in enumerate(data["nudges"]):
                if not isinstance(nudge, dict):
                    violations.append(f"nudges[{i}] must be a dict")
                    continue
                for key in schema["nudge_keys"]:
                    if key not in nudge:
                        violations.append(f"nudges[{i}] missing key: '{key}'")
                if "recommended_question_ids" in nudge:
                    if not isinstance(nudge["recommended_question_ids"], list):
                        violations.append(f"nudges[{i}] 'recommended_question_ids' must be a list")

    if violations:
        raise SchemaViolation(agent_name, violations)

    return data


def validate_evaluation(data, agent_name="Evaluator"):
    """Validate evaluation output against the contract schema."""
    violations = []
    schema = EVALUATION_SCHEMA

    if not isinstance(data, dict):
        raise SchemaViolation(agent_name, ["Evaluation must be a JSON object"])

    for key in schema["required_keys"]:
        if key not in data:
            violations.append(f"Missing required key: '{key}'")

    if "score" in data:
        score = data["score"]
        if not isinstance(score, (int, float)) or not (0 <= score <= 10):
            violations.append(f"'score' must be a number between 0 and 10, got: {score}")

    if "approved" in data:
        if not isinstance(data["approved"], bool):
            violations.append(f"'approved' must be boolean, got: {type(data['approved']).__name__}")

    if violations:
        raise SchemaViolation(agent_name, violations)

    return data
