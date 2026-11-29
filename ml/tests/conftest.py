"""Shared fixtures. Tests that need the dataset or a trained model skip when those are missing
(python -m common.data, python -m ml.train)."""
import os
from pathlib import Path

import pytest

from common.schema import EVENTS_FILE
from ml.dataset import load_events
from ml.schema import MODEL_DIR

needs_data = pytest.mark.skipif(not EVENTS_FILE.exists(), reason="run python -m common.data first")


@pytest.fixture(scope="session")
def events():
    if not EVENTS_FILE.exists():
        pytest.skip("run python -m common.data first")
    return load_events()


@pytest.fixture(scope="session")
def model_dir() -> Path:
    d = Path(os.environ.get("DTE_MODEL_DIR", MODEL_DIR))
    if not (d / "meta.json").exists():
        pytest.skip("run python -m ml.train first (or set DTE_MODEL_DIR)")
    return d
