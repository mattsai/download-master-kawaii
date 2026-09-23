from __future__ import annotations

from pathlib import Path

try:
    from vault_crypto import vault_file_format, vault_plaintext_size
except ImportError:
    from .vault_crypto import vault_file_format, vault_plaintext_size


def _has_positive_size(value: object) -> bool:
    try:
        return int(value or 0) > 0
    except (TypeError, ValueError):
        return False


def _optimized_successor_path(stored_path: Path) -> Path | None:
    if stored_path.suffix.lower() not in {".dvlt", ".dvlt2"}:
        return None
    candidate = stored_path.with_name(f"{stored_path.stem}.dvlt3")
    if candidate.exists() and vault_file_format(candidate) == "v3":
        return candidate
    return None


def repair_vault_item_storage_reference(item: dict) -> bool:
    """Repair stale index metadata after a completed vault optimization.

    Older interrupted runs can leave index.json pointing at a removed .dvlt2
    file even though the optimized .dvlt3 file was written successfully.
    """

    stored_value = str(item.get("path", "")).strip()
    if not stored_value:
        return False

    changed = False
    stored_path = Path(stored_value)
    detected_format = vault_file_format(stored_path) if stored_path.exists() else ""
    if not detected_format:
        successor_path = _optimized_successor_path(stored_path)
        if successor_path is None:
            return False
        stored_path = successor_path
        detected_format = "v3"
        item["path"] = str(successor_path)
        item["stored_name"] = successor_path.name
        changed = True

    if detected_format and str(item.get("vault_format", "")).lower() != detected_format:
        item["vault_format"] = detected_format
        changed = True

    if str(item.get("stored_name", "")) != stored_path.name:
        item["stored_name"] = stored_path.name
        changed = True

    if not _has_positive_size(item.get("filesize_bytes")):
        try:
            item["filesize_bytes"] = vault_plaintext_size(stored_path)
            changed = True
        except (OSError, ValueError):
            pass

    return changed
