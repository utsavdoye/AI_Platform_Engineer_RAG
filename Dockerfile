FROM python:3.13-slim

# no .pyc files, and log lines appear as they are written
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# the service runs as an ordinary user, not as root
RUN useradd --create-home --uid 1000 app
WORKDIR /srv

COPY requirements.txt .
# PyTorch first, from its CPU-only index: the default build carries GPU libraries a container
# like this cannot use and is several times larger. Everything else comes from PyPI.
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir -r requirements.txt

COPY app ./app
RUN mkdir data && chown app:app data
USER app

# fetch the embedding model while building, so the first sync does not wait for a download
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-small-en-v1.5')"

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=4)"
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
