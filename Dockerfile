# Local-Agent in a container.
#
#   docker build -t local-agent .
#   docker run --rm -v "$HOME/Documents:/docs:ro" -v local-agent-data:/data local-agent index /docs
#   docker run --rm -v local-agent-data:/data local-agent find "quarterly budget"
#   docker run --rm -p 127.0.0.1:8000:8000 -v local-agent-data:/data local-agent serve --host 0.0.0.0
#
# The index is stored in /data. Mount a volume there to keep it.
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TOKENIZERS_PARALLELISM=false \
    LOCAL_AGENT_HOME=/data \
    HF_HOME=/data/hf-cache

RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY search ./search
COPY web ./web
RUN pip install --no-cache-dir ".[ocr]"

VOLUME ["/data"]
EXPOSE 8000
ENTRYPOINT ["local-agent"]
CMD ["status"]
