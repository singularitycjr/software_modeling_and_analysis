"""
Message Bus for inter-agent communication.

Agents publish messages to topics; other agents subscribe and receive them.
Each message carries a sender, topic, payload, and timestamp.

Improvement: the bus now distinguishes between log events (telemetry) and
task/result messages (coordination). The publish_task helper sends a message
with msg_type="task" to a targeted agent topic, making agent-to-agent
communication real rather than write-only (§2.1.2 / §2.3.3).
"""
import json
import time
from datetime import datetime


class Message:
    def __init__(self, sender, topic, payload, msg_type="data"):
        self.sender = sender
        self.topic = topic
        self.payload = payload
        self.msg_type = msg_type
        self.timestamp = datetime.now().isoformat()

    def to_dict(self):
        return {
            "sender": self.sender,
            "topic": self.topic,
            "payload": self.payload,
            "msg_type": self.msg_type,
            "timestamp": self.timestamp,
        }


class MessageBus:
    def __init__(self):
        self._subscribers = {}
        self._log = []

    def subscribe(self, topic, callback):
        if topic not in self._subscribers:
            self._subscribers[topic] = []
        self._subscribers[topic].append(callback)

    def publish(self, message):
        entry = message.to_dict()
        self._log.append(entry)
        topic = message.topic
        if topic in self._subscribers:
            for cb in self._subscribers[topic]:
                cb(entry)

    def publish_task(self, topic, sender, payload):
        """Publish a task or coordination message (not just a log event)."""
        msg = Message(sender=sender, topic=topic, payload=payload, msg_type="task")
        self.publish(msg)

    def get_log(self):
        return list(self._log)

    def get_coordination_messages(self):
        """Return only task/result messages, excluding telemetry logs."""
        return [m for m in self._log if m.get("msg_type") in ("task", "result")]

    def clear_log(self):
        self._log = []
