"""
Base Agent class for the Multi-Agent System.

Each agent has:
- A name and role description
- Access to the shared message bus
- Access to a shared memory store
- The ability to send and receive messages
"""
from mas.message_bus import Message


class BaseAgent:
    def __init__(self, name, role, message_bus, shared_memory):
        self.name = name
        self.role = role
        self.bus = message_bus
        self.memory = shared_memory
        self.bus.subscribe(f"to.{self.name}", self._on_message)

    def _on_message(self, msg):
        self.handle_message(msg)

    def handle_message(self, msg):
        raise NotImplementedError

    def send(self, topic, payload, msg_type="data", **metadata):
        msg = Message(sender=self.name, topic=topic, payload=payload, msg_type=msg_type, **metadata)
        self.bus.publish(msg)

    def write_memory(self, key, value):
        self.memory[key] = value

    def read_memory(self, key, default=None):
        return self.memory.get(key, default)
