import os
import sys
from pathlib import Path
from typing import Optional

# Base directory
BASE_DIR = Path(__file__).resolve().parent.parent

# Core directories
INPUT_DIR = BASE_DIR / "input"
FAILED_DIR = INPUT_DIR / "failed"
PROCESSED_DIR = BASE_DIR / "processed"
NOTES_DIR = PROCESSED_DIR / "notes"
RAW_DIR = PROCESSED_DIR / "raw"
INDEX_DIR = PROCESSED_DIR / "index"
EXPORTS_DIR = PROCESSED_DIR / "exports"
DB_PATH = INDEX_DIR / "brain.db"
STATIC_DIR = BASE_DIR / "app" / "static"

# Ensure all directories exist
for directory in [INPUT_DIR, FAILED_DIR, PROCESSED_DIR, NOTES_DIR, RAW_DIR, INDEX_DIR, EXPORTS_DIR, STATIC_DIR]:
    directory.mkdir(parents=True, exist_ok=True)

# LLM & Embedding Server URLs
LLAMA_SERVER_URL = os.getenv("SECOND_BRAIN_LLM_URL", "http://127.0.0.1:8081").rstrip("/")
LLAMA_EMBED_URL = os.getenv("SECOND_BRAIN_EMBED_URL", "http://127.0.0.1:8082").rstrip("/")

# Candidate model search locations
MODEL_SEARCH_DIRS = [
    Path(os.getenv("SECOND_BRAIN_MODELS_DIR", "")) if os.getenv("SECOND_BRAIN_MODELS_DIR") else None,
    Path.home() / "LLM" / "GGUF",
    BASE_DIR / "runtime" / "models",
    BASE_DIR / "models",
]
MODEL_SEARCH_DIRS = [p for p in MODEL_SEARCH_DIRS if p is not None]

# Preferred model candidate names
CHAT_MODEL_CANDIDATES = [
    os.getenv("SECOND_BRAIN_CHAT_MODEL"),
    "Qwen3-4B-Q4_K_M.gguf",
    "Mistral-7B-Instruct-v0.3-Q4_K_M.gguf",
    "Qwen3.6-35B-A3B-UD-IQ4_XS.gguf",
    "Llama-3.2-3B-Instruct-Q4_K_M.gguf",
]
CHAT_MODEL_CANDIDATES = [c for c in CHAT_MODEL_CANDIDATES if c]

EMBED_MODEL_CANDIDATES = [
    os.getenv("SECOND_BRAIN_EMBED_MODEL"),
    "Qwen3-Embedding-0.6B-Q8_0.gguf",
]
EMBED_MODEL_CANDIDATES = [c for c in EMBED_MODEL_CANDIDATES if c]


def find_model_file(candidates: list[str]) -> Optional[Path]:
    """Find the first matching GGUF model file across search directories."""
    for model_name in candidates:
        if not model_name:
            continue
        p = Path(model_name)
        if p.is_file():
            return p
        for search_dir in MODEL_SEARCH_DIRS:
            candidate_path = search_dir / model_name
            if candidate_path.is_file():
                return candidate_path
    return None


DEFAULT_CHAT_MODEL_PATH: Optional[Path] = find_model_file(CHAT_MODEL_CANDIDATES)
DEFAULT_EMBED_MODEL_PATH: Optional[Path] = find_model_file(EMBED_MODEL_CANDIDATES)

# Chunking & Synthesis Parameters
CHUNK_SIZE_CHARS = 1800
CHUNK_OVERLAP_CHARS = 250
PDF_MAP_REDUCE_THRESHOLD_CHARS = 18000
