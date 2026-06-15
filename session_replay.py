"""Multi-session replay driver — Task 3 "So What" evidence generator.

The single learning trace (``input/学习轨迹.json``) actually spans six real
sessions (S_001..S_006). This driver re-runs the memory-enabled orchestrator
once per session using a CUMULATIVE prefix: session k sees all activity with a
timestamp up to and including S_k's logout. Each run loads the LTM produced by
the previous run, so across the six sessions the LTM accumulates:

  * a mastery trajectory (accuracy per session) for every topic,
  * an error-pattern history with occurrence counts and improving/persistent status,
  * nudge-effectiveness rates (credited when a nudged topic improves next session),
  * decayed mastery estimates and regression-risk flags (Ebbinghaus forgetting).

The result is written to ``output/05_memory_demonstration.json`` and printed.

Usage:  python session_replay.py        (SIMULATION_MODE is forced on)
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Force simulation mode so the replay needs no live API key and is reproducible.
os.environ["SIMULATION_MODE"] = "true"
os.environ.setdefault("MEMORY_ENABLED", "true")

from config import INPUT_DIR, OUTPUT_DIR, LTM_DIR, DECAY_LAMBDA  # noqa: E402
from utils import load_json, save_json, parse_timestamp  # noqa: E402
from mas.orchestrator import Orchestrator  # noqa: E402
from mas.memory.ltm import LongTermMemory  # noqa: E402

TRACE_FILE = os.path.join(INPUT_DIR, "学习轨迹.json")
FOLLOWUP_FILE = os.path.join(INPUT_DIR, "学习轨迹_followup.json")
BANK_FILE = os.path.join(INPUT_DIR, "题库.json")
SESSIONS_DIR = os.path.join(INPUT_DIR, "sessions")


def _load_combined_trace():
    """Load the real trace and, if present, append the synthetic follow-up trace.

    The follow-up (``学习轨迹_followup.json``) is a clearly-labelled continuation
    in which the student re-practices the previously-failed, nudged topics and
    improves. The original trace clusters every topic's exercises inside a single
    session, so on its own it cannot exhibit cross-session improvement; the
    follow-up is what lets the memory demonstrate improvement, nudge-effectiveness
    crediting, and error-pattern resolution.
    """
    trace = load_json(TRACE_FILE)
    if os.path.exists(FOLLOWUP_FILE):
        fu = load_json(FOLLOWUP_FILE)
        lt = trace["learning_trace"]
        flt = fu["learning_trace"]
        lt["notes"].extend(flt.get("notes", []))
        lt["exercise_logs"].extend(flt.get("exercise_logs", []))
        lt["error_history"].extend(flt.get("error_history", []))
        lt["session_timestamps"].extend(flt.get("session_timestamps", []))
    return trace


def _build_cumulative_trace(trace, cutoff):
    """Return a trace containing only activity with timestamp <= cutoff."""
    lt = trace["learning_trace"]

    def keep(item):
        try:
            return parse_timestamp(item["timestamp"]) <= cutoff
        except Exception:
            return False

    return {
        "student_profile": trace["student_profile"],
        "learning_trace": {
            "notes": [n for n in lt["notes"] if keep(n)],
            "exercise_logs": [e for e in lt["exercise_logs"] if keep(e)],
            "error_history": [er for er in lt["error_history"] if keep(er)],
            "session_timestamps": [s for s in lt["session_timestamps"]
                                   if parse_timestamp(s["logout_time"]) <= cutoff],
        },
    }


def _latest_session_index(student_id):
    """Read the latest session_index entry from the on-disk LTM (fresh reader)."""
    ltm = LongTermMemory(LTM_DIR, DECAY_LAMBDA).load(student_id)
    si = ltm.get("session_index", [])
    return si[-1] if si else {}


def _build_demonstration(student_id, per_session):
    """Assemble the final longitudinal demonstration from the on-disk LTM."""
    ltm = LongTermMemory(LTM_DIR, DECAY_LAMBDA).load(student_id)
    estimates = ltm.get("mastery_estimates", {})
    regression_risk = [{"topic": t, **e} for t, e in estimates.items() if e.get("regression_risk")]
    decayed = [
        {"topic": t, "mastery": e.get("mastery"), "mastery_level": e.get("mastery_level"),
         "days_since_last_activity": e.get("days_since_last_activity")}
        for t, e in estimates.items() if e.get("days_since_last_activity")
    ]
    return {
        "student_id": student_id,
        "total_sessions": ltm.get("total_sessions"),
        "global_risk_level": ltm.get("global_risk_level"),
        "behavioral_tags": ltm.get("behavioral_tags"),
        "nudge_effectiveness": ltm.get("nudge_effectiveness"),
        "mastery_trajectory": ltm.get("mastery_trajectory"),
        "mastery_estimates": estimates,
        "regression_risk_topics": regression_risk,
        "decayed_topics": sorted(decayed, key=lambda x: -(x.get("days_since_last_activity") or 0)),
        "error_patterns": ltm.get("error_patterns"),
        "session_index": ltm.get("session_index"),
        "per_session_summary": per_session,
    }


def _print_summary(demo):
    print("\n" + "=" * 60)
    print("LONGITUDINAL MEMORY — REPLAY SUMMARY")
    print("=" * 60)
    print(f"Student: {demo['student_id']}  |  Sessions replayed: {demo['total_sessions']}")
    print(f"Global risk level: {demo['global_risk_level']}  |  Tags: {demo['behavioral_tags']}")

    print("\n— Mastery trajectory (last accuracy per topic) —")
    for topic, pts in sorted(demo["mastery_trajectory"].items(),
                             key=lambda kv: -len(kv[1]))[:10]:
        series = " -> ".join(f"{int(p['accuracy']*100)}%" for p in pts)
        print(f"  {topic[:28]:<28} ({len(pts)} pts): {series}")

    print("\n— Nudge effectiveness (closed feedback loop) —")
    for t, v in demo["nudge_effectiveness"].items():
        print(f"  {t:<12} sent={v.get('sent',0):>2}  acted_on={v.get('acted_on',0):>2}  "
              f"rate={v.get('rate',0):.0%}")

    print("\n— Regression-risk topics (decay crossed proficiency) —")
    for r in demo["regression_risk_topics"]:
        print(f"  ! {r['topic']}: mastery now {r.get('mastery', 0):.0%} "
              f"({r.get('mastery_level')})")
    if not demo["regression_risk_topics"]:
        print("  (none in this short 3-week window — decay present but above threshold)")

    print("\n— Error-pattern history —")
    for p in demo["error_patterns"]:
        print(f"  [{p.get('status','?'):<10}] {p.get('description','')[:50]} "
              f"(seen {p.get('occurrence_count',0)}x)")

    print("\n— Session index (cumulative accuracy trend) —")
    for s in demo["session_index"]:
        print(f"  {s.get('session')} avg_acc={s.get('avg_accuracy', 0):.0%}  "
              f"gaps={s.get('gaps_found')}  nudges={s.get('nudges_sent')}  "
              f"improved={s.get('topics_improved')}  regressed={s.get('topics_regressed')}")

    print("\nDemonstration written to output/05_memory_demonstration.json")
    print("Per-student LTM written to ltm/%s.json" % demo["student_id"])


def run_replay():
    trace = _load_combined_trace()
    bank = load_json(BANK_FILE)
    windows = trace["learning_trace"]["session_timestamps"]
    student_id = trace["student_profile"]["student_id"]

    # Reset the LTM so a replay is fully reproducible from a clean cold start.
    ltm_path = os.path.join(LTM_DIR, f"{student_id}.json")
    if os.path.exists(ltm_path):
        os.remove(ltm_path)
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    per_session = []
    for idx, sess in enumerate(windows, start=1):
        cutoff = parse_timestamp(sess["logout_time"])
        sub = _build_cumulative_trace(trace, cutoff)
        sess_dir = os.path.join(SESSIONS_DIR, sess["session_id"])
        os.makedirs(sess_dir, exist_ok=True)
        with open(os.path.join(sess_dir, "学习轨迹.json"), "w", encoding="utf-8") as f:
            json.dump(sub, f, ensure_ascii=False, indent=2)
        with open(os.path.join(sess_dir, "题库.json"), "w", encoding="utf-8") as f:
            json.dump(bank, f, ensure_ascii=False, indent=2)

        session_meta = {
            "id": sess["session_id"], "idx": idx, "student_id": student_id,
            "now": cutoff.isoformat(),
            "start": parse_timestamp(sess["login_time"]).isoformat(),
        }
        print(f"\n{'#' * 60}\n# Replay session {idx}/{len(windows)}: {sess['session_id']} "
              f"(cumulative activity up to {cutoff.date()})\n{'#' * 60}")
        Orchestrator().run(input_dir=sess_dir, session_meta=session_meta)
        per_session.append({
            "session": sess["session_id"], "idx": idx, "date": sess["login_time"],
            **_latest_session_index(student_id),
        })

    demonstration = _build_demonstration(student_id, per_session)
    save_json(os.path.join(OUTPUT_DIR, "05_memory_demonstration.json"), demonstration)
    _print_summary(demonstration)
    return demonstration


if __name__ == "__main__":
    run_replay()
