# One image for Luka's two services (the topics are in ml/INTERFACE.md):
#   python -m ml.service          the activity model: MQTT in and out, HTTP on port 8010
#   python -m ml.service.replay   the replay of the recorded days onto MQTT
# Build from the ml folder: docker build -t dte-ml ./ml
FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY service/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY . /app/ml
ENV PYTHONUNBUFFERED=1 DTE_DATA_DIR=/data ML_PORT=8010
EXPOSE 8010
CMD ["python", "-m", "ml.service"]
