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
QUALITY_THRESHOLD = 7      # minimum score for evaluation approval

# ========== Simulation Mode ==========
# Set to True to use pre-crafted mock LLM responses (no real API calls).
# Useful for demo, testing, or when the API key is invalid/expired.
SIMULATION_MODE = os.environ.get("SIMULATION_MODE", "false").lower() == "true"
