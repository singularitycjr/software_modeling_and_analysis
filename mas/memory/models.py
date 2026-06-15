"""Data models and pure helpers for the two-tier memory (Task 3).

This module is I/O-free on purpose: constants, the Ebbinghaus decay function,
mastery classification, and the LTM template. Keeping them here lets the stores
and the MemoryAgent share one source of truth.
"""
from __future__ import annotations

import math
from typing import Any, Dict

SCHEMA_VERSION = "1.0"

# Conceptual nudge types. Note the JSON keys used by the NudgeGenerator differ
# slightly ("practice_nudge"), so callers map through NUDGE_TYPE_KEYS.
NUDGE_TYPES = ["provocation", "practice", "reflection"]
NUDGE_TYPE_KEYS = {
    "provocation": "provocation",
    "practice": "practice_nudge",
    "reflection": "reflection_nudge",
}

# Mastery classification thresholds (accuracy-based), aligned with config.
NOVICE_MAX = 0.5
DEVELOPING_MAX = 0.7
ADVANCED_MIN = 0.85


def classify_mastery(accuracy: float) -> str:
    """Map a raw accuracy to a discrete mastery level."""
    if accuracy >= ADVANCED_MIN:
        return "advanced"
    if accuracy >= DEVELOPING_MAX:
        return "proficient"
    if accuracy >= NOVICE_MAX:
        return "developing"
    return "novice"


def ebbinghaus_decay(mastery: float, days: float, lam: float) -> float:
    """Exponential forgetting curve: m(t) = m(t-1) * exp(-lam * dt).

    Monotonic decreasing in ``days`` and bounded below by 0 (asymptotic, never
    reaches it), so a previously-mastered topic fades but never disappears.
    """
    if days <= 0:
        return mastery
    return mastery * math.exp(-lam * days)


def fresh_ltm(student_id: str, first_seen: str, lam: float) -> Dict[str, Any]:
    """Empty LTM profile for a brand-new student (cold start)."""
    return {
        "schema_version": SCHEMA_VERSION,
        "student_id": student_id,
        "first_seen": first_seen,
        "last_seen": first_seen,
        "total_sessions": 0,
        "decay_lambda": lam,
        "learning_style_inferred": None,
        "global_risk_level": "unknown",
        "behavioral_tags": [],
        # Student Profile -> nudge effectiveness (closes the feedback loop).
        "nudge_effectiveness": {
            t: {"sent": 0, "acted_on": 0, "unverified": 0, "rate": 0.0} for t in NUDGE_TYPES
        },
        # Nudges awaiting next-session attribution.
        "pending_nudge_attribution": [],
        # Mastery Trajectory: topic -> [MasteryPoint, ...].
        "mastery_trajectory": {},
        # Current (possibly decayed) mastery estimate per topic.
        "mastery_estimates": {},
        # Error Pattern History.
        "error_patterns": [],
        # Session History Index.
        "session_index": [],
        # Lightweight per-topic snapshot used to compute the next delta.
        "last_student_index": None,
    }


def snapshot_student_index(student_index: Dict[str, Any]) -> Dict[str, Any]:
    """Reduce a full student_index to the per-topic summary delta math needs."""
    snap = {}
    for topic, stats in student_index.get("topics", {}).items():
        snap[topic] = {
            "accuracy": round(stats.get("accuracy", 0.0), 4),
            "total_exercises": stats.get("total_exercises", 0),
            "unresolved_error_ids": [
                e.get("error_id") for e in stats.get("unresolved_errors", []) if isinstance(e, dict)
            ],
        }
    return snap
