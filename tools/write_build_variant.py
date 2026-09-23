from __future__ import annotations

import json
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_PATH = REPO_ROOT / "build_variant.json"
VALID_VARIANTS = {"private", "public"}


def main() -> int:
    raw_variant = sys.argv[1] if len(sys.argv) > 1 else "private"
    variant = raw_variant.strip().lower()
    if variant not in VALID_VARIANTS:
        raise SystemExit(f"Unsupported APP_VARIANT '{raw_variant}'. Expected one of: private, public")

    payload = {
        "app_variant": variant,
        "vault_enabled": variant == "private",
    }
    OUTPUT_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUTPUT_PATH.name} for APP_VARIANT={variant}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
