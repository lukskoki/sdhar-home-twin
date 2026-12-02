"""ml/model/meta.json is an interface between ml and the backend (docs/mqtt.md): these tests fail
when a key the backend reads disappears, or when the backend's limits drift from the model's."""
from __future__ import annotations

import copy

import pytest

from backend.tests.helpers import BASELINES
from backend.twin import limits as L


def test_meta_has_every_key_the_backend_reads(meta):
    L.check_meta(meta)


@pytest.mark.parametrize("section, key", [(s, k) for s, ks in L.META_KEYS.items() for k in (ks or [None])])
def test_a_missing_meta_key_fails_loudly(meta, section, key):
    broken = copy.deepcopy(meta)
    if key is None:
        del broken[section]
    else:
        del broken[section][key]
    with pytest.raises(L.LimitsError):
        L.from_dicts(broken, BASELINES)


def test_limits_come_from_meta(meta, limits):
    assert limits.house_gap_s == 60 * meta["stale"]["all_min"]
    assert limits.ambient_outage_s == 60 * meta["stale"]["ambient_min"]
    assert set(limits.stale_s) == set(meta["silence"]["longest_silence_min"])


def test_stale_limits_equal_the_models_silence_limits(meta, limits):
    validation = pytest.importorskip("ml.validation")
    model = validation.SilenceCheck.from_dict(meta["silence"]).limit_min
    assert {s: v * 60 for s, v in model.items()} == pytest.approx(limits.stale_s)


def test_seek_rule_equals_the_model_services(limits):
    pytest.importorskip("lightgbm")
    from ml.service.core import MAX_JUMP
    assert limits.seek_jump_s == MAX_JUMP.total_seconds()


def test_the_shipped_baselines_load():
    lim = L.load()
    assert lim.not_detected_s > 0 and set(lim.sleep_cap_s) == {"user1", "user2"}


def test_the_models_lookback_comes_from_meta_when_it_has_the_key(meta):
    assert L.from_dicts({**meta, L.LOOKBACK_KEY: 180}, BASELINES).model_lookback_s == 180 * 60
    assert "meta.json" in L.from_dicts({**meta, L.LOOKBACK_KEY: 180}, BASELINES).sources["model_lookback_s"]


def test_without_the_key_the_lookback_falls_back_to_the_models_constant(meta):
    lim = L.from_dicts({k: v for k, v in meta.items() if k != L.LOOKBACK_KEY}, BASELINES)
    assert lim.model_lookback_s == L.LOOKBACK_FALLBACK_MIN * 60 and "not in" in lim.sources["model_lookback_s"]
    features = pytest.importorskip("ml.features")
    assert features.LOOKBACK_MIN == L.LOOKBACK_FALLBACK_MIN
