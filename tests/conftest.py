from __future__ import annotations

import pytest

from mfa.config import Config, load_config
from mfa.ingestion.adapters.base import RawBundle
from tests.fixtures.synth_m5 import make_bundle


@pytest.fixture(scope="session")
def cfg() -> Config:
    return load_config()


@pytest.fixture(scope="session")
def bundle() -> RawBundle:
    return make_bundle()


@pytest.fixture(autouse=True)
def quiet_console():
    """The CLI turns the terminal view on for its own output stream; it must not outlive the test that did it."""
    yield
    from mfa import console

    console.disable()
