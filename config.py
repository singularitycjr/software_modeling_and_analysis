import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INPUT_DIR = os.path.join(BASE_DIR, "input")
OUTPUT_DIR = os.path.join(BASE_DIR, "output")

# ========== DeepSeek API Configuration ==========
DEEPSEEK_API_KEY = os.environ.get("DEEPSEEK_API_KEY", "sk-e75e17b85a8a4fd8a73c90cb5a8674ee")
DEEPSEEK_BASE_URL = "https://api.deepseek.com/v1"
DEEPSEEK_MODEL = "deepseek-v4-pro"

# ========== LLM Parameters ==========
LLM_TEMPERATURE = 0.3
LLM_TIMEOUT = 30  # seconds per API call

# ========== MAS Configuration ==========
MAX_REFLECTION_ROUNDS = 2  # max debate rounds between evaluator and other agents

# ========== Simulation Mode ==========
# Set to True to use pre-crafted mock LLM responses (no real API calls).
# Useful for demo, testing, or when the API key is invalid/expired.
SIMULATION_MODE = os.environ.get("SIMULATION_MODE", "false").lower() == "true"

# ========== Long-Short Term Memory (Task 3) ==========
# Persistent per-student profiles are stored as JSON files under LTM_DIR.
LTM_DIR = os.path.join(BASE_DIR, "ltm")
# Master toggle: when False the pipeline behaves exactly like the stateless baseline.
MEMORY_ENABLED = os.environ.get("MEMORY_ENABLED", "true").lower() != "false"
# Ebbinghaus forgetting-curve decay rate (lambda). Half-life ~= ln(2)/lambda ~= 69 days.
DECAY_LAMBDA = float(os.environ.get("DECAY_LAMBDA", "0.01"))
# Accuracy improvement (percentage points) required to credit a nudge as "acted on".
EFFECTIVENESS_DELTA_PP = 10
# Mastery classification thresholds (accuracy).
MASTERY_NOVICE = 0.5
MASTERY_DEVELOPING = 0.7
MASTERY_ADVANCED = 0.85
PROFICIENCY_THRESHOLD = MASTERY_DEVELOPING  # accuracy >= 0.7 is "proficient"
# A topic untouched for this many days is considered stale (stale-improvement flag).
STALE_DAYS = 7
