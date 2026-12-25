FROM ghcr.io/astral-sh/uv:python3.14-trixie-slim
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --locked --no-dev --no-editable --compile-bytecode
USER nobody
CMD ["/app/.venv/bin/monobank-mcp"]
