"""Environment-backed runtime settings constructing frozen C8 GlassboxRuntimeConfig."""

from __future__ import annotations

from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

from src.contracts.schemas import MAX_BUNDLE_BYTES, MAX_SAMPLE_ROWS, GlassboxRuntimeConfig


class GlassboxSettings(BaseSettings):
    """Pydantic-settings loader reading GLASSBOX_* environment variables."""

    model_config = SettingsConfigDict(env_prefix="GLASSBOX_", extra="ignore")

    host: Literal["127.0.0.1", "localhost"] = "127.0.0.1"
    port: int = 8130
    mlflow_uri: str = "http://127.0.0.1:5050"
    phoenix_uri: str = "http://127.0.0.1:6007"
    max_bundle_bytes: int = MAX_BUNDLE_BYTES
    max_sample_rows: int = MAX_SAMPLE_ROWS

    def to_runtime_config(self) -> GlassboxRuntimeConfig:
        """Materialize and validate the frozen AST-pure C8 GlassboxRuntimeConfig."""
        return GlassboxRuntimeConfig(
            host=self.host,
            port=self.port,
            mlflow_uri=self.mlflow_uri,
            phoenix_uri=self.phoenix_uri,
            max_bundle_bytes=self.max_bundle_bytes,
            max_sample_rows=self.max_sample_rows,
        )


def load_runtime_config() -> GlassboxRuntimeConfig:
    """Load current GLASSBOX_* environment settings into a validated GlassboxRuntimeConfig."""
    return GlassboxSettings().to_runtime_config()
