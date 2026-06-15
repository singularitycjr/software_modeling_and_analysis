"""MemoryAgent: the MAS's sole authority over STM and LTM (Task 3).

The existing agents never touch the underlying stores directly. Instead they
pull longitudinal context through ``get_context_for`` / ``preferred_nudge_type``
/ ``trajectory_trend``, and the MemoryAgent owns the four pipeline hooks:
init_session -> compute_delta -> record_nudge_types -> consolidate.

Consolidation runs the design's six-step lifecycle (mastery points, error
patterns, nudge-effectiveness attribution, Ebbinghaus decay, session index,
atomic persist) and is the only place LTM is mutated.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from mas.base_agent import BaseAgent
from mas.memory.ltm import LongTermMemory
from mas.memory.stm import ShortTermMemory
from mas.memory.models import (
    NUDGE_TYPES, NUDGE_TYPE_KEYS, classify_mastery, ebbinghaus_decay,
    snapshot_student_index,
)
from config import LTM_DIR, DECAY_LAMBDA, EFFECTIVENESS_DELTA_PP, PROFICIENCY_THRESHOLD


class MemoryAgent(BaseAgent):
    def __init__(self, message_bus, shared_memory):
        super().__init__(
            name="MemoryAgent",
            role="Owns short- and long-term memory; provides longitudinal context",
            message_bus=message_bus,
            shared_memory=shared_memory,
        )
        self.ltm = LongTermMemory(LTM_DIR, DECAY_LAMBDA)
        self.stm: Optional[ShortTermMemory] = None
        self._student_id: Optional[str] = None

    def handle_message(self, msg):
        # Memory is pulled by the orchestrator; the single-threaded MAS has no
        # event-driven concurrency, so there is nothing to subscribe to here.
        pass

    @property
    def ltm_data(self) -> Dict[str, Any]:
        return self.ltm.load(self._student_id) if self._student_id else {}

    # ------------------------------------------------------------------
    # Hook 1: session initialization (before TraceAnalyzer)
    # ------------------------------------------------------------------
    def init_session(self, student_id: str, session_meta: Optional[Dict[str, Any]] = None) -> None:
        self._student_id = student_id
        meta = session_meta or {}
        session = {
            "id": meta.get("id", f"sess_{datetime.utcnow().strftime('%Y%m%d%H%M%S')}"),
            "student_id": student_id,
            "idx": meta.get("idx"),
            "start": meta.get("start") or datetime.utcnow().isoformat(),
            "now": meta.get("now") or datetime.utcnow().isoformat(),  # grounded "today"
            "phase": "init",
        }
        # Loading LTM here also performs the cold-start (fresh profile) if absent.
        self.ltm.load(student_id, first_seen=session["start"])
        self.stm = ShortTermMemory(self.memory, session)
        self.send("system.log", {
            "status": "memory_session_init", "stage": "MemoryAgent",
            "student_id": student_id, "session_id": session["id"],
            "prior_sessions": self.ltm_data.get("total_sessions", 0),
        })

    # ------------------------------------------------------------------
    # Hook 2: delta computation (right after TraceAnalyzer builds the index)
    # ------------------------------------------------------------------
    def compute_delta(self, student_index: Dict[str, Any]) -> Dict[str, Any]:
        if self.stm is None:
            return {}
        current = snapshot_student_index(student_index)
        prev = self.ltm_data.get("last_student_index") or {}
        first = not prev
        accuracy_changes, improved, regressed = [], [], []
        new_errors, resolved_errors = [], []
        for topic, cur in current.items():
            if topic not in prev:
                continue
            d_pp = round((cur["accuracy"] - prev[topic]["accuracy"]) * 100, 1)
            if abs(d_pp) >= 1:
                accuracy_changes.append({
                    "topic": topic, "prev": prev[topic]["accuracy"],
                    "current": cur["accuracy"], "delta_pp": d_pp,
                })
            if d_pp >= EFFECTIVENESS_DELTA_PP:
                improved.append(topic)
            elif d_pp <= -EFFECTIVENESS_DELTA_PP:
                regressed.append(topic)
            prev_err = set(prev[topic].get("unresolved_error_ids", []))
            cur_err = set(cur.get("unresolved_error_ids", []))
            for e in cur_err - prev_err:
                new_errors.append({"topic": topic, "error_id": e})
            for e in prev_err - cur_err:
                resolved_errors.append({"topic": topic, "error_id": e})
        delta = {
            "first_session": first,
            "session_idx": self.stm.session.get("idx"),
            "accuracy_changes": accuracy_changes,
            "improved": improved,
            "regressed": regressed,
            "new_errors": new_errors,
            "resolved_errors": resolved_errors,
        }
        self.stm.set_delta(delta)
        self.send("system.log", {
            "status": "memory_delta_computed", "stage": "MemoryAgent",
            "improved": len(improved), "regressed": len(regressed),
            "resolved_errors": len(resolved_errors), "first_session": first,
        })
        return delta

    # ------------------------------------------------------------------
    # Context injection for downstream agents
    # ------------------------------------------------------------------
    def get_context_for(self, agent_name: str) -> str:
        """Assemble a longitudinal-context string for LLM prompt injection."""
        if self.stm is None:
            return ""
        delta = self.stm.delta or {}
        ltm = self.ltm_data
        lines: List[str] = []

        if not delta.get("first_session"):
            lines.append("=== Longitudinal Context (from LTM) ===")
            chg = delta.get("accuracy_changes", [])
            if chg:
                lines.append("Mastery change since last session:")
                for c in chg:
                    way = "improved" if c["delta_pp"] > 0 else "declined"
                    lines.append(f"  - {c['topic']}: {c['prev']:.0%} -> {c['current']:.0%} "
                                 f"({way} {c['delta_pp']:+.1f}pp)")
            if delta.get("resolved_errors"):
                lines.append("Resolved errors: " + ", ".join(
                    f"{e['topic']}:{e['error_id']}" for e in delta["resolved_errors"]))
            if delta.get("new_errors"):
                lines.append("New errors: " + ", ".join(
                    f"{e['topic']}:{e['error_id']}" for e in delta["new_errors"]))
            for topic, points in ltm.get("mastery_trajectory", {}).items():
                if len(points) >= 2:
                    a0, a1 = points[-2].get("accuracy", 0), points[-1].get("accuracy", 0)
                    trend = "improving" if a1 > a0 + 0.02 else ("regressing" if a1 < a0 - 0.02 else "flat")
                    lines.append(f"  - trajectory {topic}: trend={trend} ({len(points)} sessions)")

        patterns = ltm.get("error_patterns", [])
        active = [p for p in patterns if p.get("status") in ("persistent", "improving", "new")]
        if active:
            lines.append("Cross-session error-pattern history:")
            for p in active:
                lines.append(f"  - [{p.get('status', '?')}] {p.get('description', '?')} "
                             f"(seen {p.get('occurrence_count', 0)}x)")
        return "\n".join(lines)

    def preferred_nudge_type(self) -> Optional[str]:
        """The student's most effective nudge type so far (>=2 sent), or None."""
        eff = self.ltm_data.get("nudge_effectiveness", {})
        rated = [(t, v) for t, v in eff.items() if v.get("sent", 0) >= 2]
        if not rated:
            return None
        return max(rated, key=lambda kv: kv[1].get("rate", 0))[0]

    def trajectory_trend(self, topic: str) -> Optional[str]:
        points = self.ltm_data.get("mastery_trajectory", {}).get(topic, [])
        if len(points) < 2:
            return None
        a0, a1 = points[-2].get("accuracy", 0), points[-1].get("accuracy", 0)
        if a1 > a0 + 0.02:
            return "improving"
        if a1 < a0 - 0.02:
            return "regressing"
        return "flat"

    # ------------------------------------------------------------------
    # Hook 3: record nudges dispatched (after NudgeGenerator)
    # ------------------------------------------------------------------
    def record_nudge_types(self, nudge_result: Dict[str, Any]) -> None:
        if self.stm is None:
            return
        nudges = nudge_result.get("nudges")
        if isinstance(nudges, dict):
            nudges = nudges.get("nudges", [])
        index_topics = list((self.stm.read("student_index") or {}).get("topics", {}).keys())
        for n in nudges or []:
            # Normalize the (possibly free-form) nudge topic onto a real index
            # topic so effectiveness attribution can match it across sessions.
            topic = self._match_index_topic(n.get("gap_topic", ""), index_topics)
            types = [t for t in NUDGE_TYPES if n.get(NUDGE_TYPE_KEYS[t])]
            if topic and types:
                self.stm.record_nudge(topic, types)

    @staticmethod
    def _match_index_topic(raw: str, index_topics: List[str]) -> str:
        if not raw:
            return raw
        if raw in index_topics:
            return raw
        for t in index_topics:
            if t and (t in raw or raw in t):
                return t
        return raw

    # ------------------------------------------------------------------
    # Hook 4: consolidation (session end) — the six-step lifecycle
    # ------------------------------------------------------------------
    def consolidate(self, student_id: str) -> Dict[str, Any]:
        if self.stm is None:
            return {}
        ltm = self.ltm.load(student_id)
        student_index = self.stm.read("student_index") or {}
        topics = student_index.get("topics", {})
        gap_result = self.stm.read("gap_result") or {}
        rule_flags_by_topic = self._flags_by_topic(gap_result.get("rule_based_gaps", []))
        session_now = self.stm.session.get("now")
        session_idx = self._session_idx(ltm)
        session_id = self.stm.session.get("id")
        lam = ltm.get("decay_lambda", DECAY_LAMBDA)

        prev_snapshot = ltm.get("last_student_index") or {}
        prev_estimates = ltm.get("mastery_estimates", {})
        delta = self.stm.delta or {}

        # ---- Step 1: append MasteryPoints + update mastery estimates ----
        trajectory = ltm.setdefault("mastery_trajectory", {})
        estimates = ltm.setdefault("mastery_estimates", {})
        topics_improved = topics_regressed = 0
        for topic, stats in topics.items():
            acc = stats.get("accuracy", 0.0)
            trajectory.setdefault(topic, []).append({
                "session": session_id, "session_idx": session_idx, "date": session_now,
                "accuracy": round(acc, 4), "mastery_level": classify_mastery(acc),
                "flag_types": rule_flags_by_topic.get(topic, []),
                "exercised": stats.get("total_exercises", 0) > 0,
            })

            prev_ex = prev_snapshot.get(topic, {}).get("total_exercises", 0)
            exercised_now = stats.get("total_exercises", 0) > prev_ex
            prev_est = prev_estimates.get(topic, {})
            if exercised_now:
                mastery_base, last_exercised = acc, session_now
            else:
                mastery_base = prev_est.get("mastery_base", acc)
                last_exercised = prev_est.get("last_exercised_date", session_now)
            # Decay from the (undecayed) mastery at last exercise over the full gap —
            # never compound decay across sessions, so the curve is a clean Ebbinghaus trace.
            days = self._days_between(last_exercised, session_now)
            mastery = ebbinghaus_decay(mastery_base, days, lam)
            regression_risk = mastery_base >= PROFICIENCY_THRESHOLD and mastery < PROFICIENCY_THRESHOLD
            estimates[topic] = {
                "mastery": round(mastery, 4), "mastery_base": round(mastery_base, 4),
                "mastery_level": classify_mastery(mastery),
                "last_exercised_session": session_id if exercised_now
                else prev_est.get("last_exercised_session"),
                "last_exercised_date": last_exercised,
                "days_since_last_activity": stats.get("days_since_last_activity"),
                "regression_risk": regression_risk,
            }
            if prev_snapshot:
                d_pp = (acc - prev_snapshot.get(topic, {}).get("accuracy", acc)) * 100
                if d_pp >= EFFECTIVENESS_DELTA_PP:
                    topics_improved += 1
                elif d_pp <= -EFFECTIVENESS_DELTA_PP:
                    topics_regressed += 1

        # ---- Step 1b / Step 4: decay topics in estimates but absent this trace ----
        for topic, est in list(estimates.items()):
            if topic in topics:
                continue
            base = est.get("mastery_base", est.get("mastery", 0))
            days = self._days_between(est.get("last_exercised_date"), session_now)
            new_m = ebbinghaus_decay(base, days, lam)
            est["mastery"] = round(new_m, 4)
            est["mastery_level"] = classify_mastery(new_m)
            est["regression_risk"] = base >= PROFICIENCY_THRESHOLD and new_m < PROFICIENCY_THRESHOLD

        # ---- Step 2: update error patterns ----
        self._update_error_patterns(ltm, session_id, session_now)

        # ---- Step 3: resolve pending nudge attributions, then queue new ones ----
        self._resolve_pending_nudges(ltm, topics)
        self._queue_pending_nudges(ltm, session_id, session_now, topics)

        # ---- Step 5: session index ----
        avg_acc = round(sum(t.get("accuracy", 0) for t in topics.values()) / max(len(topics), 1), 4)
        confirmed = self._confirmed_gap_count(gap_result)
        ltm.setdefault("session_index", []).append({
            "session": session_id, "session_idx": session_idx, "date": session_now,
            "gaps_found": confirmed, "nudges_sent": len(self.stm.nudge_types_sent),
            "avg_accuracy": avg_acc, "topics_improved": topics_improved,
            "topics_regressed": topics_regressed,
            "improved_topics": delta.get("improved", []),
            "regressed_topics": delta.get("regressed", []),
            "resolved_errors": [e["error_id"] for e in delta.get("resolved_errors", [])],
            "new_errors": [e["error_id"] for e in delta.get("new_errors", [])],
        })

        # ---- top-level profile fields ----
        if not ltm.get("first_seen"):
            ltm["first_seen"] = session_now
        ltm["last_seen"] = session_now
        ltm["total_sessions"] = ltm.get("total_sessions", 0) + 1
        ltm["learning_style_inferred"] = student_index.get("student_profile", {}).get("learning_style")
        ltm["global_risk_level"] = self._global_risk(ltm, confirmed)
        ltm["behavioral_tags"] = self._behavioral_tags(ltm, gap_result)
        ltm["last_student_index"] = snapshot_student_index(student_index)

        # ---- Step 6: atomic persist ----
        self.ltm.save(student_id, ltm)
        self.send("system.log", {
            "status": "memory_consolidated", "stage": "MemoryAgent",
            "total_sessions": ltm["total_sessions"],
            "regression_risks": sum(1 for e in estimates.values() if e.get("regression_risk")),
            "error_patterns": len(ltm.get("error_patterns", [])),
        })

        self.stm = None  # clear STM; ready for the next session
        return ltm

    def public_view(self, ltm: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """LTM without the bulky internal bookkeeping fields (for output/UI)."""
        data = ltm if ltm is not None else self.ltm_data
        return {k: v for k, v in data.items()
                if k not in ("last_student_index", "pending_nudge_attribution")}

    # ===================== consolidation helpers =====================
    @staticmethod
    def _flags_by_topic(rule_gaps):
        return {g.get("topic"): [f.get("type") for f in g.get("flags", [])] for g in rule_gaps}

    def _session_idx(self, ltm):
        idx = self.stm.session.get("idx")
        return idx if idx is not None else ltm.get("total_sessions", 0) + 1

    @staticmethod
    def _days_between(d1, d2):
        if not d1 or not d2:
            return 0
        try:
            t1 = datetime.fromisoformat(str(d1).replace("Z", "+00:00"))
            t2 = datetime.fromisoformat(str(d2).replace("Z", "+00:00"))
            return max((t2 - t1).days, 0)
        except Exception:
            return 0

    def _update_error_patterns(self, ltm, session_id, now):
        patterns = ltm.setdefault("error_patterns", [])
        current = self.stm.read("behavioral_patterns") or []
        existing = {self._pattern_key(p.get("description", "")): p for p in patterns}
        seen = set()
        for c in current:
            key = self._pattern_key(c.get("description", ""))
            if not key:
                continue
            seen.add(key)
            if key in existing:
                p = existing[key]
                p["occurrence_count"] = p.get("occurrence_count", 0) + 1
                p["last_seen"] = now
                if session_id not in p.setdefault("sessions", []):
                    p["sessions"].append(session_id)
                p["status"] = self._pattern_status(p)
            else:
                p = {
                    "pattern_id": f"pat_{len(patterns) + 1:03d}",
                    "type": c.get("pattern_type", "recurring_misconception"),
                    "description": c.get("description", ""),
                    "first_seen": now, "last_seen": now,
                    "occurrence_count": 1, "sessions": [session_id],
                    "status": "new",
                    "related_topics": c.get("affected_topics", []),
                    "root_cause": c.get("root_cause"),
                }
                patterns.append(p)
                existing[key] = p
        for p in patterns:
            if self._pattern_key(p.get("description", "")) not in seen:
                p["absent_streak"] = p.get("absent_streak", 0) + 1
                if p.get("absent_streak", 0) >= 2:
                    p["status"] = "resolved"
            else:
                p["absent_streak"] = 0

    @staticmethod
    def _pattern_key(desc):
        return "".join(sorted(set(ch for ch in desc.lower() if ch.isalnum())))[:40]

    @staticmethod
    def _pattern_status(p):
        cnt = p.get("occurrence_count", 1)
        if cnt >= 3:
            return "persistent"
        if cnt >= 2:
            return "improving"
        return "new"

    def _resolve_pending_nudges(self, ltm, current_topics):
        pending = ltm.get("pending_nudge_attribution", [])
        eff = ltm.get("nudge_effectiveness",
                      {t: {"sent": 0, "acted_on": 0, "unverified": 0, "rate": 0.0} for t in NUDGE_TYPES})
        still = []
        for entry in pending:
            topic = entry.get("topic")
            cur_acc = current_topics.get(topic, {}).get("accuracy")
            if cur_acc is None:
                entry["age"] = entry.get("age", 0) + 1
                if entry.get("age", 0) < 3:
                    still.append(entry)
                continue
            if cur_acc - entry.get("sent_accuracy", 0) >= EFFECTIVENESS_DELTA_PP / 100.0:
                for t in entry.get("types", []):
                    e = eff.setdefault(t, {"sent": 0, "acted_on": 0, "unverified": 0, "rate": 0.0})
                    e["acted_on"] += 1
                    e["unverified"] += 1  # correlational, not causal
        for v in eff.values():
            v["rate"] = round(v["acted_on"] / v["sent"], 3) if v.get("sent") else 0.0
        ltm["nudge_effectiveness"] = eff
        ltm["pending_nudge_attribution"] = still

    def _queue_pending_nudges(self, ltm, session_id, now, current_topics):
        eff = ltm.setdefault("nudge_effectiveness",
                             {t: {"sent": 0, "acted_on": 0, "unverified": 0, "rate": 0.0} for t in NUDGE_TYPES})
        for rec in self.stm.nudge_types_sent:
            ltm.setdefault("pending_nudge_attribution", []).append({
                "topic": rec.get("topic"), "types": rec.get("types", []),
                "sent_session": session_id, "sent_date": now,
                "sent_accuracy": current_topics.get(rec.get("topic"), {}).get("accuracy", 0),
                "age": 0,
            })
            for t in rec.get("types", []):
                eff.setdefault(t, {"sent": 0, "acted_on": 0, "unverified": 0, "rate": 0.0})["sent"] += 1

    @staticmethod
    def _confirmed_gap_count(gap_result):
        rep = gap_result.get("gap_report") or {}
        return len(rep.get("confirmed_gaps", [])) if isinstance(rep, dict) else 0

    @staticmethod
    def _global_risk(ltm, confirmed_gaps):
        persistent = sum(1 for p in ltm.get("error_patterns", []) if p.get("status") == "persistent")
        if persistent >= 1 or confirmed_gaps >= 5:
            return "high"
        if confirmed_gaps >= 2:
            return "moderate"
        return "low"

    @staticmethod
    def _behavioral_tags(ltm, gap_result):
        tags = []
        if any(p.get("status") == "persistent" for p in ltm.get("error_patterns", [])):
            tags.append("cross_topic_confusion_prone")
        for g in gap_result.get("rule_based_gaps", []):
            if any(f.get("type") == "overconfident" for f in g.get("flags", [])):
                tags.append("overconfident_on_easy_topics")
                break
        return tags
