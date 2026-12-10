"""config.yaml (non-secret) + .env (secrets), validated at startup."""

from __future__ import annotations

import os
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from core.boxes import BoxFormat
from core.schema import EngineName, RunSettings

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.yaml"


class ConfigError(Exception):
    """A setting is missing or invalid. The message names it; it never contains secret values."""


class Secrets(BaseSettings):
    """Secrets from the environment or .env. Any extra .env entry can be used as a {NAME} in the gateway."""

    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_file_encoding="utf-8", extra="allow")

    LLMFOUNDRY_BASE_URL: str | None = None
    LLMFOUNDRY_TOKEN: SecretStr | None = None
    SHELF_DATA: str | None = None

    def get(self, name: str) -> str | None:
        v = getattr(self, name, None)
        if v is None:  # extra .env entries (pydantic-settings lower-cases their keys), then the environment
            v = (self.model_extra or {}).get(name.lower()) or os.environ.get(name)
        if isinstance(v, SecretStr):
            v = v.get_secret_value()
        return v or None

    def __repr__(self) -> str:  # never show extra .env values, which may be secrets
        return f"Secrets(fields={sorted(type(self).model_fields)}, extra={sorted(self.model_extra or {})})"


class Gateway(BaseModel):
    """Where requests go. Only the URL and headers depend on it, never the request body."""

    model_config = ConfigDict(extra="forbid")
    provider: str  # labels recorded in results
    route: str | None = None
    base_url: str
    headers: dict[str, str] = Field(default_factory=dict)
    chat_path: str = "/v1/chat/completions"  # vlm engine
    decisions_path: str = "/alpha/decisions"  # decision engine


class Price(BaseModel):
    input: float  # USD per 1M input tokens
    output: float  # USD per 1M output tokens


class ImageTokens(BaseModel):
    """Dry-run estimate only: fixed N per image, or ceil(w/patch_px) * ceil(h/patch_px) up to cap."""

    fixed: int | None = None
    patch_px: int = 32
    cap: int = 2048


class ImageLimits(BaseModel):
    """Images are padded (grey, right/bottom) until they meet these limits."""

    min_side: int = 0
    min_pixels: int = 0
    max_aspect: float = 0  # long/short side; 0 = no limit


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")
    engine: EngineName
    price: Price | None = None
    box_format: BoxFormat | None = None  # vlm only: how the model writes boxes
    image_tokens: ImageTokens = Field(default_factory=ImageTokens)
    image_limits: ImageLimits = Field(default_factory=ImageLimits)

    @model_validator(mode="after")
    def _vlm_needs_box_format(self) -> Model:
        if self.engine == "vlm" and self.box_format is None:
            raise ValueError("vlm models need a box_format")
        return self


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_dir: str
    results_dir: str = "results"
    gateway: Gateway
    defaults: dict[EngineName, str]
    models: dict[str, Model]
    run: RunSettings
    webapp_models: list[str] | None = None  # models the Shelf Watch web app shows and runs; None = all

    @model_validator(mode="after")
    def _defaults_exist(self) -> AppConfig:
        for engine, name in self.defaults.items():
            self.model(name, engine)
        unknown = [n for n in self.webapp_models or [] if n not in self.models]
        if unknown:
            raise ConfigError(f"webapp_models has unknown models {unknown}; config.yaml has {sorted(self.models)}")
        return self

    def model(self, name: str, engine: EngineName) -> Model:
        """Look up a model and check it belongs to the engine. Fails with the available names."""
        m = self.models.get(name)
        available = sorted(k for k, v in self.models.items() if v.engine == engine)
        if m is None or m.engine != engine:
            raise ConfigError(f"unknown {engine} model {name!r}; config.yaml has {available}")
        return m


def load_config(path: Path = CONFIG_PATH) -> AppConfig:
    if not path.exists():
        raise ConfigError(f"config file not found: {path}")
    try:
        return AppConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except (ValidationError, ConfigError) as e:
        raise ConfigError(f"invalid {path.name}:\n{e}") from None


def load_secrets() -> Secrets:
    return Secrets()


def dataset_dir(cfg: AppConfig, secrets: Secrets, override: str | None = None) -> Path:
    """--data beats SHELF_DATA beats config.yaml (a relative dataset_dir is read from the project folder)."""
    d = Path(override or secrets.SHELF_DATA or os.environ.get("SHELF_DATA") or ROOT / cfg.dataset_dir)
    if not d.is_dir():
        raise ConfigError(f"dataset folder not found: {d} (set --data, SHELF_DATA or dataset_dir)")
    return d
