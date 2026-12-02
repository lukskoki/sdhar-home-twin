"""The alert rules' version: a hash of everything that decides whether an alert is raised.

Alert-rule decisions are made on the validation days 41-47 only (python -m backend.evaluate). Once
decided, the rules are frozen in backend/config/frozen_rules.json, and tests/test_rules.py fails if
they change without being validated and frozen again. The test days 48-62 are evaluated once per
rule version (python -m backend.evaluate --final), guarded by backend/reports/test_runs.json.

The version covers the rule code (alerts, routines, the time rules of fidelity), the settings
sections they read, the learned baselines and the limits read from ml/model/meta.json.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import yaml

from backend.twin.limits import BASELINES_FILE, META_FILE, ROOT, SETTINGS_FILE

RULE_CODE = ["backend/twin/alerts.py", "backend/twin/routines.py", "backend/twin/fidelity.py"]
SETTINGS_SECTIONS = ["hall_rule", "routines", "alerts"]
BASELINE_KEYS = ["routines", "not_detected_s", "sleep_cap_s"]
META_KEYS = ["version", "silence", "stale"]
FROZEN_FILE = ROOT / "backend" / "config" / "frozen_rules.json"


def rules_version() -> str:
    h = hashlib.sha256()
    for path in RULE_CODE:
        h.update(path.encode())
        h.update((ROOT / path).read_bytes())
    settings = yaml.safe_load(SETTINGS_FILE.read_text())
    baselines = json.loads(BASELINES_FILE.read_text())
    meta = json.loads(META_FILE.read_text())
    parts = {"settings": {k: settings.get(k) for k in SETTINGS_SECTIONS},
             "baselines": {k: baselines.get(k) for k in BASELINE_KEYS},
             "meta": {k: meta.get(k) for k in META_KEYS}}
    h.update(json.dumps(parts, sort_keys=True).encode())
    return h.hexdigest()[:12]


def frozen() -> dict | None:
    return json.loads(FROZEN_FILE.read_text()) if FROZEN_FILE.exists() else None
