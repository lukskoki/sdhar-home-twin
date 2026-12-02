"""python -m backend: the twin's backend as a service (MQTT in, SQLite, REST/WebSocket and the dashboard).

Environment
  MQTT_HOST        the broker (no MQTT if empty: the API only serves an empty state)
  MQTT_PORT        default 1883
  MQTT_USERNAME    and MQTT_PASSWORD, if the broker asks for them
  MQTT_PREFIX      first part of every topic, default "home"
  BACKEND_PORT     HTTP port, default 8020
  BACKEND_DB       the SQLite file, default data/twin.sqlite ($DTE_DATA_DIR/twin.sqlite in Docker)
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

import uvicorn

from common.bus import Broker
from common.schema import DATA_DIR
from backend.api import create_app
from backend.service import TwinService
from backend.store import Store
from backend.twin import limits as limits_mod

log = logging.getLogger("backend")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    lim = limits_mod.load()
    settings = limits_mod.settings()
    log.info("limits: house gap %.0f min, ambient outage %.0f min, not detected %.0f min (model %s, baselines "
             "of days %s)", lim.house_gap_s / 60, lim.ambient_outage_s / 60, lim.not_detected_s / 60,
             lim.model_version, lim.sources["not_detected_s"].split("days ")[-1])
    store = Store(Path(os.environ.get("BACKEND_DB") or DATA_DIR / "twin.sqlite"))
    broker = Broker.from_env()
    service = TwinService(lim, store, broker if broker.host else None, settings).start()
    if not broker.host:
        log.info("MQTT_HOST is not set: no input")
    port = int(os.environ.get("BACKEND_PORT", "8020"))
    log.info("dashboard and API on port %d (API docs at /docs)", port)
    pushes = float(settings.get("service", {}).get("ws_pushes_per_s", 2))
    uvicorn.run(create_app(service, pushes), host="0.0.0.0", port=port, access_log=False, log_level="warning")


if __name__ == "__main__":
    main()
