"""
Entry point for the MAS Agentic Tutor.

Usage: python main.py
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mas.orchestrator import Orchestrator


if __name__ == "__main__":
    orchestrator = Orchestrator()
    result = orchestrator.run()
