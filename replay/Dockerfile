# The replay service (docs/replay.md): python -m replay
# Build from the repository root, because it uses common/ too:
#   docker build -f replay/Dockerfile -t dte-replay .
FROM python:3.13-slim
WORKDIR /app
COPY replay/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY common /app/common
COPY replay /app/replay
ENV PYTHONUNBUFFERED=1 DTE_DATA_DIR=/data
CMD ["python", "-m", "replay"]
