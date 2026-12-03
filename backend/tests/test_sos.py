"""The system-of-systems descriptor (backend/sos.py, GET /api/sos and /api/sos/view): a proposed use
case, built from the running twin's real outputs, that never carries the dataset's labels."""
from __future__ import annotations

import json

import pytest

from backend import sos
from backend.service import TwinService
from backend.store import Store
from backend.tests.helpers import at
from backend.tests.test_alert_history import clock, put_alert
from backend.twin import views

pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from backend.api import create_app  # noqa: E402

METRICS = {"sleep": {"value": 7.5, "unit": "h", "source": "activity model (SLEEP, status ok)", "provenance": "estimated",
                     "unobserved_share": 0.02, "note": None, "onset": "23:10", "wake": "06:40"},
           "meals": {"value": 2, "unit": "meals", "source": "activity model (EAT, status ok), at home",
                     "provenance": "estimated", "unobserved_share": 0.3, "note": "at least: part of the day was out of home or unobserved"}}


def keys_anywhere(v, out=None):
    out = set() if out is None else out
    if isinstance(v, dict):
        for k, x in v.items():
            out.add(k)
            keys_anywhere(x, out)
    elif isinstance(v, list):
        for x in v:
            keys_anywhere(x, out)
    return out


def assert_no_dataset_labels(doc):
    assert "label" not in keys_anywhere(doc)            # nor the alert's own carer name for itself
    assert "true_activity" not in json.dumps(doc)       # not as a key, a topic or a word


def test_a_fresh_twin_says_it_has_nothing_instead_of_inventing_numbers(limits, tmp_path):
    service = TwinService(limits, Store(tmp_path / "twin.sqlite"))
    doc = sos.describe(views.state(service.state), "abc123", ["GET /api/state"])
    assert tuple(doc) == sos.TOP_LEVEL_KEYS
    assert doc["status"] == "proposed - no partner system is connected"
    assert doc["system"]["kind"] == "digital shadow" and doc["system"]["rules_version"] == "abc123"
    assert doc["system"]["model_version"] == limits.model_version      # no estimate yet: meta.json's
    assert {e["id"] for e in doc["exchanges"]} == {"latest-alert", "dose-not-confirmed", "one-day", "health"}
    assert all(set(e["payload"]) == {"note"} for e in doc["exchanges"])
    assert_no_dataset_labels(doc)


def test_every_partner_is_proposed_and_named():
    doc = sos.describe({}, "v", [])
    ids = [c["id"] for c in doc["constituents"]]
    assert ids == ["gp-ehr", "pharmacy-dispenser", "homecare-agency", "alarm-centre", "family-app", "municipality"]
    for c in doc["constituents"]:
        assert c["status"] == "proposed" and c["owner"] and c["consumes"] and c["provides"] and c["interface"]
    assert all(set(x) <= set(ids) | {sos.SYSTEM_ID} for x in (e["needs"] for e in doc["emergent"]))
    assert {i["id"] for i in doc["open_issues"]} == {"consent-gdpr", "liability", "contract-versioning", "partner-fidelity"}


def test_api_sos_builds_its_examples_from_the_twins_real_outputs(limits, tmp_path):
    store = Store(tmp_path / "twin.sqlite")
    store.put_daily({"user": "user2", "date": "2022-06-14", "coverage": 1.0, "metrics": METRICS}, 3, at(0))
    store.put_daily({"user": "user2", "date": "2022-06-15", "coverage": 0.08, "metrics": {}}, 3, at(0))   # a stub
    put_alert(store, "breakfast", 3)
    put_alert(store, "dose", 3, kind="medication_not_confirmed", activity="TAKE MEDS",
              since="2022-06-14T20:51:24.000000Z", title="Medication not confirmed")
    store.commit()
    service = TwinService(limits, store)
    clock(service, at(10))
    res = TestClient(create_app(service)).get("/api/sos")
    assert res.status_code == 200 and res.headers["content-type"].startswith("application/json")
    doc = res.json()
    assert tuple(doc) == sos.TOP_LEVEL_KEYS
    assert "GET /api/sos" in doc["system"]["interfaces"]["rest"] and "WS /ws" in doc["system"]["interfaces"]["rest"]
    assert doc["system"]["interfaces"]["mqtt"][0]["topic"] == "home/twin/residents/{user}/state"
    ex = {e["id"]: e for e in doc["exchanges"]}
    assert ex["latest-alert"]["payload"]["id"] == "dose"                       # the newest one
    assert ex["dose-not-confirmed"]["payload"]["kind"] == "medication_not_confirmed"
    day = ex["one-day"]["payload"]
    assert (day["user"], day["date"]) == ("user2", "2022-06-14")
    assert day["metrics"]["sleep"] == {"value": 7.5, "unit": "h", "source": "activity model (SLEEP, status ok)",
                                       "provenance": "estimated", "unobserved_share": 0.02, "note": None}
    assert ex["health"]["payload"]["ts"] is not None
    assert_no_dataset_labels(doc)


def test_api_sos_view_is_a_self_contained_html_page(limits, tmp_path):
    client = TestClient(create_app(TwinService(limits, Store(tmp_path / "twin.sqlite"))))
    res = client.get("/api/sos/view")
    assert res.status_code == 200 and res.headers["content-type"].startswith("text/html")
    page = res.text
    assert "Proposed contract" in page and 'href="/api/sos"' in page
    assert "http://" not in page and "https://" not in page                   # no CDN: works offline
    embedded = page.split('type="application/json">', 1)[1].split("</script>", 1)[0]
    assert json.loads(embedded)["status"] == sos.STATUS


def test_no_value_can_close_the_embedded_script():
    page = sos.view_html({"status": "</script><script>alert(1)</script> & more"})
    embedded = page.split('type="application/json">', 1)[1].split("</script>", 1)[0]
    assert json.loads(embedded)["status"] == "</script><script>alert(1)</script> & more"
