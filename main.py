"""
Entry point for the MAS Agentic Tutor.

Usage: python main.py
"""
import sys
import os
import argparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mas.orchestrator import Orchestrator


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["legacy", "optimized"], default="optimized")
    parser.add_argument("--output-dir", default=None)
    args = parser.parse_args()
    orchestrator = Orchestrator(mode=args.mode, output_dir=args.output_dir)
    result = orchestrator.run()
