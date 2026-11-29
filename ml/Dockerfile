# The activity model service (docs/ml.md): python -m ml.service, MQTT in and out, HTTP on port 8010.
# The same image runs the end-to-end check, python -m ml.service.smoke.
# Build from the repository root, because it uses common/ too:
#   docker build -f ml/Dockerfile -t dte-ml .
FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY ml/service/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY common /app/common
COPY ml /app/ml
ENV PYTHONUNBUFFERED=1 DTE_DATA_DIR=/data ML_PORT=8010
EXPOSE 8010
CMD ["python", "-m", "ml.service"]
