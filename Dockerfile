# Citefind in a container.
#
#   docker build -t citefind .
#   docker run --rm -v "$HOME/Documents:/docs:ro" -v citefind-data:/data citefind index /docs
#   docker run --rm -v citefind-data:/data citefind find "quarterly budget"
#   docker run --rm -p 127.0.0.1:8000:8000 -v citefind-data:/data citefind serve --host 0.0.0.0
#
# The index is stored in /data. Mount a volume there to keep it.
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TOKENIZERS_PARALLELISM=false \
    CITEFIND_HOME=/data \
    HF_HOME=/data/hf-cache

RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY citefind ./citefind
# Old package name, kept for one release (see compat/search/__init__.py).
COPY compat ./compat
RUN pip install --no-cache-dir ".[ocr]"

VOLUME ["/data"]
EXPOSE 8000
ENTRYPOINT ["citefind"]
CMD ["status"]
