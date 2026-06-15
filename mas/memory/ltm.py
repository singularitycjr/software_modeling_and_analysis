"""Long-Term Memory: persistent per-student profiles stored as JSON files.

One file per student under ``ltm_dir`` (e.g. ``ltm/STU_2023001.json``). Writes
are atomic — write to ``<id>.json.tmp`` then ``os.replace`` — so a crash
mid-consolidation leaves either the previous file or the new one intact, never
a truncated write (Invariant M1 in the design).
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, Optional

from mas.memory.models import fresh_ltm


class LongTermMemory:
    def __init__(self, ltm_dir: str, decay_lambda: float = 0.01):
        self.ltm_dir = ltm_dir
        self.decay_lambda = decay_lambda
        os.makedirs(self.ltm_dir, exist_ok=True)
        self._cache: Dict[str, Dict[str, Any]] = {}

    def path(self, student_id: str) -> str:
        return os.path.join(self.ltm_dir, f"{student_id}.json")

    def load(self, student_id: str, first_seen: Optional[str] = None) -> Dict[str, Any]:
        """Load (and cache) a student's LTM, or create a fresh one on cold start."""
        if student_id in self._cache:
            return self._cache[student_id]
        p = self.path(student_id)
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
        else:
            data = fresh_ltm(student_id, first_seen or "", self.decay_lambda)
        self._cache[student_id] = data
        return data

    def save(self, student_id: str, data: Dict[str, Any]) -> None:
        """Atomic persist: temp file + os.replace (crash-safe)."""
        os.makedirs(self.ltm_dir, exist_ok=True)
        tmp = self.path(student_id) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, default=str)
        os.replace(tmp, self.path(student_id))
        self._cache[student_id] = data

    def drop_cache(self, student_id: Optional[str] = None) -> None:
        if student_id is None:
            self._cache.clear()
        else:
            self._cache.pop(student_id, None)
