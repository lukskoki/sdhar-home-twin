"""The alert rules are frozen after validation on days 41-47, and the test days are evaluated once per
rule version (backend/rules.py, backend/evaluate.py)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone

import pandas as pd
import pytest

from backend import evaluate, rules


def test_the_rules_are_the_frozen_ones():
    """Fails when a rule changes. Re-run `make eval-validation` (days 41-47), review the report, and
    freeze the new version in backend/config/frozen_rules.json."""
    assert rules.rules_version() == rules.frozen()["rules_version"]


def test_the_frozen_version_has_its_validation_report():
    fz = rules.frozen()
    assert fz["validated_on_days"] == [41, 47]
    assert (rules.ROOT / fz["report"]).exists()


def test_final_refuses_unfrozen_rules(monkeypatch, capsys):
    monkeypatch.setattr(evaluate, "frozen", lambda: {"rules_version": "something-else"})
    assert evaluate.main(["--final"]) == 2
    assert "not frozen" in capsys.readouterr().err


def test_final_refuses_a_second_run_of_the_same_version(monkeypatch, tmp_path, capsys):
    runs = tmp_path / "test_runs.json"
    runs.write_text(json.dumps({rules.rules_version(): {"date": "2026-12-01", "report": "x.md"}}))
    monkeypatch.setattr(evaluate, "TEST_RUNS", runs)
    monkeypatch.setattr(evaluate, "frozen", lambda: {"rules_version": rules.rules_version()})
    assert evaluate.main(["--final"]) == 2
    assert "already evaluated" in capsys.readouterr().err


@dataclass
class Window:
    routine_id: str = "user2-take-meds-2"
    user: str = "user2"
    activity: str = "TAKE MEDS"
    seen_min: int = 1
    start: datetime = datetime(2022, 6, 2, 20, 0, tzinfo=timezone.utc)
    deadline: datetime = datetime(2022, 6, 2, 21, 0, tzinfo=timezone.utc)
    status: str = "raised"
    confidence: str | None = "low"
    reasons: tuple = ()
    seen: int = 0
    seen_later_at: datetime | None = None


def labels(*rows):
    df = pd.DataFrame(rows, columns=["user", "start", "end", "activity"])
    df["start"] = pd.to_datetime(df["start"], utc=True)
    df["end"] = pd.to_datetime(df["end"], utc=True)
    return df


def test_a_raised_notice_for_a_labelled_dose_is_a_false_alert():
    lb = labels(("user2", "2022-06-02T19:00Z", "2022-06-02T20:30Z", "READ"),
                ("user2", "2022-06-02T20:30Z", "2022-06-02T20:32Z", "TAKE MEDS"),
                ("user2", "2022-06-02T20:32Z", "2022-06-02T23:00Z", "SLEEP"))
    r = evaluate.score(Window(), lb)
    assert r["happened"] and r["false_alert"] and not r["correct_alert"]


def test_a_confirmation_without_the_activity_at_home_is_a_miss():
    lb = labels(("user2", "2022-06-02T19:00Z", "2022-06-02T23:00Z", "SLEEP"))
    r = evaluate.score(Window(status="seen", confidence=None), lb)
    assert r["home_all_span"] and r["miss_at_home"]


def test_out_or_unlabelled_is_not_home():
    lb = labels(("user2", "2022-06-02T19:00Z", "2022-06-02T20:10Z", "SLEEP"),
                ("user2", "2022-06-02T20:10Z", "2022-06-02T23:00Z", "OUT HOME"))
    r = evaluate.score(Window(status="suppressed", confidence=None), lb)
    assert not r["home_all_span"] and not r["miss_at_home"]
