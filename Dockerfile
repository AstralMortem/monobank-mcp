FROM ghcr.io/astral-sh/uv:python3.14-trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends poppler-utils && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --locked --no-dev --no-editable --compile-bytecode
# The model downloader keeps temporary files in HF_HOME, and nobody has no home folder.
ENV DATA_DIR=/data HF_HOME=/tmp/huggingface
RUN install -d -o nobody /data
USER nobody
CMD ["/app/.venv/bin/monobank-mcp"]
