"""
Message Bus for inter-agent communication.

Agents publish messages to topics; other agents subscribe and receive them.
Each message carries a sender, topic, payload, and timestamp.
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

    def get_log(self):
        return list(self._log)

    def clear_log(self):
        self._log = []
