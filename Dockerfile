FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=10000

WORKDIR /app

RUN addgroup --system ailene && adduser --system --ingroup ailene ailene

COPY pyproject.toml README.md ./
COPY src ./src
COPY web ./web

RUN python -m pip install --upgrade pip && pip install .

USER ailene

EXPOSE 10000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD ["CMD-SHELL", "python -c 'import os,urllib.request; urllib.request.urlopen(\"http://127.0.0.1:\"+os.getenv(\"PORT\",\"10000\")+\"/health\",timeout=3).read()'"]

CMD ["sh", "-c", "uvicorn ailene.api:app --host 0.0.0.0 --port ${PORT:-10000}"]
