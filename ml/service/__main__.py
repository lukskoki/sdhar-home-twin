"""python -m ml.service: the activity model as a service (MQTT in and out, HTTP on ML_PORT).

Environment
  MQTT_HOST       the broker (no MQTT if empty: HTTP only)
  MQTT_PORT       default 1883
  MQTT_USERNAME   and MQTT_PASSWORD, if the broker asks for them
  MQTT_PREFIX     first part of every topic, default "home"
  MQTT_RETAIN     1 (default) = the broker keeps each resident's newest estimate for late subscribers
  ML_PORT         HTTP port, default 8010
  ML_MODEL_DIR    the model to serve, default ml/model (made by python -m ml.train)
"""
from __future__ import annotations

import logging
import os

import uvicorn

from ml.predict import ActivityModel
from ml.schema import MODEL_DIR
from ml.service.api import create_app
from ml.service.bus import Broker
from ml.service.core import ActivityService
from ml.service.mqtt import ModelBridge

log = logging.getLogger("ml.service")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    model = ActivityModel.load(os.environ.get("ML_MODEL_DIR") or MODEL_DIR)
    log.info("model %s: %s, %d features, UNKNOWN below confidence %.3f, trained on days %s",
             model.version, model.meta["kind"], len(model.features), model.tau, model.meta.get("trained_on_days"))
    service = ActivityService(model)
    broker = Broker.from_env()
    bridge = None
    if broker.host:
        bridge = ModelBridge(service, broker, retain=os.environ.get("MQTT_RETAIN", "1") == "1").start()
    else:
        log.info("MQTT_HOST is not set: HTTP only")
    port = int(os.environ.get("ML_PORT", "8010"))
    log.info("HTTP on port %d (interactive page at /docs)", port)
    uvicorn.run(create_app(service, bridge), host="0.0.0.0", port=port, access_log=False, log_level="warning")


if __name__ == "__main__":
    main()
