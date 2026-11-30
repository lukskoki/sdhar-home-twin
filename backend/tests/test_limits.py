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
