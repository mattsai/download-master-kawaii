from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_APP_VARIANT = "private"
VALID_APP_VARIANTS = {"private", "public"}
BUILD_VARIANT_FILE = ROOT / "build_variant.json"


@dataclass(frozen=True)
class BuildVariant:
    app_variant: str
    vault_enabled: bool


def normalize_app_variant(value: str | None) -> str:
    candidate = (value or "").strip().lower()
    if candidate in VALID_APP_VARIANTS:
        return candidate
    return DEFAULT_APP_VARIANT


def load_build_variant(
    *,
    config_path: Path = BUILD_VARIANT_FILE,
    env: Mapping[str, str] | None = None,
) -> BuildVariant:
    runtime_env = env if env is not None else os.environ
    if "APP_VARIANT" in runtime_env:
        env_variant = normalize_app_variant(runtime_env.get("APP_VARIANT"))
        return BuildVariant(app_variant=env_variant, vault_enabled=env_variant == "private")

    if config_path.exists():
        try:
            payload = json.loads(config_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            payload = {}
        file_variant = normalize_app_variant(str(payload.get("app_variant", "")))
        return BuildVariant(app_variant=file_variant, vault_enabled=file_variant == "private")

    return BuildVariant(app_variant=DEFAULT_APP_VARIANT, vault_enabled=True)
