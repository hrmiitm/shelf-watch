from __future__ import annotations

import numpy as np
import pytest
from PIL import Image, ImageDraw

from core.config import Secrets, load_config
from core.zones import Zone

SECRET_TOKEN = "sk-test-SECRET-123"


@pytest.fixture
def cfg():
    return load_config()


@pytest.fixture
def secrets(monkeypatch) -> Secrets:
    for name in Secrets.model_fields:
        monkeypatch.delenv(name, raising=False)
    return Secrets(
        _env_file=None,
        LLMFOUNDRY_BASE_URL="https://foundry.example.com",
        LLMFOUNDRY_TOKEN=SECRET_TOKEN,
        llmfoundry_project="test-project",
    )


@pytest.fixture
def empty_secrets(monkeypatch) -> Secrets:
    for name in Secrets.model_fields:
        monkeypatch.delenv(name, raising=False)
    return Secrets(_env_file=None)


def shelf_image(w: int = 800, h: int = 600, seed: int = 0) -> Image.Image:
    """Synthetic textured 'shelf' with many corners for feature matching."""
    rng = np.random.default_rng(seed)
    img = Image.new("RGB", (w, h), (200, 200, 200))
    d = ImageDraw.Draw(img)
    for _ in range(150):
        x, y = int(rng.integers(0, w - 40)), int(rng.integers(0, h - 60))
        colour = tuple(int(c) for c in rng.integers(0, 255, 3))
        d.rectangle((x, y, x + int(rng.integers(10, 40)), y + int(rng.integers(20, 60))), fill=colour)
    return img


@pytest.fixture
def images() -> tuple[Image.Image, Image.Image]:
    return shelf_image(seed=1), shelf_image(seed=1)


@pytest.fixture
def zones() -> list[Zone]:
    return [
        Zone(zone_id="Z01", display_name="Secret Brand Cola", polygon=[(0.0, 0.0), (0.5, 0.0), (0.5, 0.5), (0.0, 0.5)]),
        Zone(zone_id="Z02", display_name="Local Juice Shelf", polygon=[(0.5, 0.5), (1.0, 0.5), (1.0, 1.0), (0.5, 1.0)]),
    ]
