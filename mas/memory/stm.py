"""Short-Term Memory: volatile, session-scoped working context (Task 3).

STM wraps the existing flat shared-memory dict that ``BaseAgent.read/write_memory``
already use, so every existing agent keeps working unchanged. On top of that
backing dict it adds session metadata, an LLM conversation buffer, the delta
snapshot (computed by MemoryAgent after the student index is built), and the
list of nudge types dispatched this session.
"""
from __future__ import annotations

from typing import Any, Dict, List


class ShortTermMemory:
    def __init__(self, backing_store: Dict[str, Any], session: Dict[str, Any]):
        # The orchestrator's ``self.memory`` dict — the six working-artifact keys
        # live here and are read/written directly by the existing agents.
        self.store = backing_store
        self.session: Dict[str, Any] = dict(session)  # {id, student_id, idx, start, now, phase}
        self.conversation: List[Dict[str, Any]] = []
        self.delta: Dict[str, Any] = {"first_session": True}
        self.nudge_types_sent: List[Dict[str, Any]] = []

    # ---- working-artifact passthroughs (back-compat with BaseAgent) ----
    def write(self, key: str, value: Any) -> None:
        self.store[key] = value

    def read(self, key: str, default: Any = None) -> Any:
        return self.store.get(key, default)

    # ---- STM-specific state ----
    def set_phase(self, phase: str) -> None:
        self.session["phase"] = phase

    def set_delta(self, delta: Dict[str, Any]) -> None:
        self.delta = delta

    def log_conversation(self, role: str, agent: str, content: str) -> None:
        self.conversation.append({"role": role, "agent": agent, "content": content})

    def record_nudge(self, topic: str, nudge_types: List[str]) -> None:
        self.nudge_types_sent.append({"topic": topic, "types": list(nudge_types)})

    def get_context(self) -> Dict[str, Any]:
        return {"session": dict(self.session), "delta": dict(self.delta)}
