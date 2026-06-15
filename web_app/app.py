import os
import sys
import json
import subprocess

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from flask import Flask, jsonify, request, render_template
from config import LTM_DIR

app = Flask(__name__)

WORKSPACE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
INPUT_DIR = os.path.join(WORKSPACE_DIR, "input")
OUTPUT_DIR = os.path.join(WORKSPACE_DIR, "output")


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/trace")
def get_trace():
    trace_path = os.path.join(INPUT_DIR, "学习轨迹.json")
    if os.path.exists(trace_path):
        with open(trace_path, "r", encoding="utf-8") as f:
            return jsonify(json.load(f))
    return jsonify({"error": "Trace not found"}), 404


@app.route("/api/questions")
def get_questions():
    questions_path = os.path.join(INPUT_DIR, "题库.json")
    if os.path.exists(questions_path):
        with open(questions_path, "r", encoding="utf-8") as f:
            return jsonify(json.load(f))
    return jsonify({"error": "Questions not found"}), 404


@app.route("/api/results")
def get_results():
    results = {}
    files = {
        "student_index": "01_student_index.json",
        "gap_analysis": "02_gap_analysis.json",
        "nudges": "03_nudges.json",
        "agent_log": "00_agent_communication_log.json",
        "mas_summary": "04_mas_summary.json",
    }
    for key, filename in files.items():
        filepath = os.path.join(OUTPUT_DIR, filename)
        if os.path.exists(filepath):
            with open(filepath, "r", encoding="utf-8") as f:
                results[key] = json.load(f)
        else:
            results[key] = None
    return jsonify(results)


@app.route("/api/analyze", methods=["POST"])
def run_analysis():
    main_py = os.path.join(WORKSPACE_DIR, "main.py")
    sim = request.json.get("simulation", True) if request.json else True
    env = os.environ.copy()
    if sim:
        env["SIMULATION_MODE"] = "true"
    try:
        result = subprocess.run(
            [sys.executable, main_py], capture_output=True, text=True, cwd=WORKSPACE_DIR,
            timeout=120, env=env,
        )
        return jsonify({"success": result.returncode == 0, "stdout": result.stdout, "stderr": result.stderr})
    except subprocess.TimeoutExpired:
        return jsonify({"success": False, "error": "Pipeline timed out after 120 seconds"})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/memory")
def get_memory():
    """Task 3: return the latest student's LTM (public view) + the demonstration."""
    ltm = None
    if os.path.isdir(LTM_DIR):
        files = [f for f in os.listdir(LTM_DIR) if f.endswith(".json")]
        if files:
            files.sort(key=lambda fn: os.path.getmtime(os.path.join(LTM_DIR, fn)), reverse=True)
            with open(os.path.join(LTM_DIR, files[0]), "r", encoding="utf-8") as f:
                ltm = json.load(f)
            ltm.pop("last_student_index", None)
            ltm.pop("pending_nudge_attribution", None)
    demo = None
    demo_path = os.path.join(OUTPUT_DIR, "05_memory_demonstration.json")
    if os.path.exists(demo_path):
        with open(demo_path, "r", encoding="utf-8") as f:
            demo = json.load(f)
    return jsonify({"ltm": ltm, "demonstration": demo})


@app.route("/api/replay", methods=["POST"])
def run_replay():
    """Task 3: run the multi-session replay driver (simulation mode)."""
    replay_py = os.path.join(WORKSPACE_DIR, "session_replay.py")
    env = os.environ.copy()
    env["SIMULATION_MODE"] = "true"
    env["MEMORY_ENABLED"] = "true"
    try:
        result = subprocess.run(
            [sys.executable, replay_py], capture_output=True, text=True,
            cwd=WORKSPACE_DIR, timeout=300, env=env,
        )
        return jsonify({
            "success": result.returncode == 0,
            "stdout": result.stdout[-4000:],
            "stderr": result.stderr[-1500:],
        })
    except subprocess.TimeoutExpired:
        return jsonify({"success": False, "error": "Replay timed out after 300 seconds"})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


if __name__ == "__main__":
    app.run(debug=True, port=5000)
