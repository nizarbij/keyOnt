from pathlib import Path

import pytest

from keystone.discovery import discover
from keystone.inference import infer

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "sample_project"
REFERENCE = ROOT / "examples" / "retail_lending.yaml"
FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture(scope="session")
def discovery():
    return discover(SAMPLE)


@pytest.fixture(scope="session")
def catalog(discovery):
    return discovery.catalog


@pytest.fixture()
def inference(discovery):
    return infer(discovery)


@pytest.fixture()
def draft(inference):
    return inference.ontology
