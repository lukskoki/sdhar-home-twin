# The twin's backend (docs/backend.md): python -m backend, MQTT in, SQLite, REST/WebSocket and the
# dashboard (frontend/) on port 8020. Build from the repository root, because it uses common/ and
# reads the model's limits from ml/model/meta.json:
#   docker build -f backend/Dockerfile -t dte-backend .
FROM python:3.13-slim
WORKDIR /app
COPY backend/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY common /app/common
COPY ml/model/meta.json /app/ml/model/meta.json
COPY backend /app/backend
COPY frontend /app/frontend
ENV PYTHONUNBUFFERED=1 DTE_DATA_DIR=/data BACKEND_PORT=8020 BACKEND_DB=/data/twin.sqlite
EXPOSE 8020
CMD ["python", "-m", "backend"]
