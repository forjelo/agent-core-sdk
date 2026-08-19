FROM python:3.13-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /opt/agentcore
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN python -m pip install --upgrade pip && \
    python -m pip install ".[ui,mcp]"

RUN useradd --create-home --uid 10001 agentcore && \
    mkdir -p /workspace /tmp/agentcore-executor && \
    chown -R agentcore:agentcore /workspace /tmp/agentcore-executor
USER agentcore

EXPOSE 8787 8765 8790
ENTRYPOINT ["agentcore"]
CMD ["--help"]
