"""Every setting in one place. Each one can be overridden with an environment variable.

Other modules read these as `config.NAME` at call time, so a test can change one value.
"""

import os

DATA_DIR = os.getenv("DATA_DIR", "data")  # downloaded Drive files are kept here

# --- Google Drive ---
# Path to the service-account key file (JSON) downloaded from Google Cloud
GOOGLE_SERVICE_ACCOUNT_FILE = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "credentials/service-account.json")
# The folder to read. Empty means every file that is shared with the service account
GDRIVE_FOLDER_ID = os.getenv("GDRIVE_FOLDER_ID", "")
MAX_FILE_MB = int(os.getenv("MAX_FILE_MB", "25"))  # larger files are reported, not downloaded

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
