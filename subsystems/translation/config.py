from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

INPUT_DIR = BASE_DIR / "input"

OUTPUT_DIR = BASE_DIR / "output"

CHUNK_LINES = 10

MAX_RETRY = 3

#MODEL = "qwen2.5:14b-instruct"
MODEL = "qwen2.5:14b"

OLLAMA_URL = "http://localhost:11434/api/chat"




WORD_DIFFERENCE = 0.40

LOG_LEVEL = "INFO"

TEMPERATURE = 0.2

TOP_P = 0.9