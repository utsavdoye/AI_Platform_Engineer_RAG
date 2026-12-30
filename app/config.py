"""Every setting in one place. Each one can be overridden with an environment variable.

Other modules read these as `config.NAME` at call time, so a test can change one value.
"""

import os

DATA_DIR = os.getenv("DATA_DIR", "data")  # downloaded Drive files are kept here
# When set, callers must send it in an X-API-Key header. Empty leaves the API open (local use).
API_KEY = os.getenv("API_KEY", "")
# The host names this API answers to; a request addressed to any other name is refused.
# On a server, set it to the server's own name and keep localhost for the container health check,
# for example ALLOWED_HOSTS=api.example.com,localhost
ALLOWED_HOSTS = os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1").replace(" ", "").split(",")

# --- Google Drive ---
# Path to the service-account key file (JSON) downloaded from Google Cloud
GOOGLE_SERVICE_ACCOUNT_FILE = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "credentials/service-account.json")
# The folder to read (the last part of its URL). Required: a sync without it is refused
GDRIVE_FOLDER_ID = os.getenv("GDRIVE_FOLDER_ID", "")
# Sub-folders with these names are not read, wherever they sit in the tree (letter case is ignored).
# Names are compared in one Unicode form, so an accented name matches however it was typed.
# An old version of a policy contradicts the current one, and the API has no user accounts: whatever
# is indexed can be read by every caller. Set it to nothing to read every folder.
GDRIVE_EXCLUDE_FOLDERS = [
    name.strip().lower()
    for name in os.getenv("GDRIVE_EXCLUDE_FOLDERS", "Archive,Restricted").split(",")
    if name.strip()
]
MAX_FILE_MB = int(os.getenv("MAX_FILE_MB", "25"))  # larger files are reported, not downloaded
SYNC_CONCURRENCY = int(os.getenv("SYNC_CONCURRENCY", "4"))  # files downloaded and processed at once

# --- Chunking ---
# 220 words is about 300 tokens, which fits the embedding model's 512-token input with room to spare
CHUNK_MAX_WORDS = int(os.getenv("CHUNK_MAX_WORDS", "220"))
CHUNK_OVERLAP_WORDS = int(os.getenv("CHUNK_OVERLAP_WORDS", "40"))  # sentences repeated between neighbours
# A section shorter than this stays with the next one. Kept low so that a one-sentence section
# ("Bereavement leave: 5 days") is still its own chunk under its own heading.
CHUNK_MIN_WORDS = int(os.getenv("CHUNK_MIN_WORDS", "12"))

# --- Embeddings ---
EMBED_MODEL = os.getenv("EMBED_MODEL", "BAAI/bge-small-en-v1.5")  # 384 numbers per vector, runs on CPU
EMBED_BATCH_SIZE = int(os.getenv("EMBED_BATCH_SIZE", "32"))
# This model was trained with a short instruction in front of questions (not in front of documents)
EMBED_QUERY_PREFIX = os.getenv(
    "EMBED_QUERY_PREFIX", "Represent this sentence for searching relevant passages: "
)
FAKE_MODELS = os.getenv("FAKE_MODELS", "0") == "1"  # offline stand-ins for the models, for tests only

# --- Search ---
# For a cluster with a login, put it in the URL: https://user:password@host:9200
OPENSEARCH_URL = os.getenv("OPENSEARCH_URL", "http://localhost:9200")

# --- Answering ---
TOP_K = int(os.getenv("TOP_K", "5"))  # how many chunks the LLM gets to read
# Chunks scoring below this are treated as "not about the question". Measured on the sample documents.
MIN_SCORE = float(os.getenv("MIN_SCORE", "0.5"))
# The same question is answered from memory for this long. 0 switches the cache off.
CACHE_TTL_SECONDS = float(os.getenv("CACHE_TTL_SECONDS", "300"))

# --- LLM: any server that speaks the OpenAI-style /chat/completions format ---
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "http://localhost:11434/v1")  # Ollama on this machine
LLM_API_KEY = os.getenv("LLM_API_KEY", "")  # Ollama needs none
LLM_MODEL = os.getenv("LLM_MODEL", "llama3.2:3b")
LLM_TIMEOUT_SECONDS = float(os.getenv("LLM_TIMEOUT_SECONDS", "120"))  # a local model can be slow
