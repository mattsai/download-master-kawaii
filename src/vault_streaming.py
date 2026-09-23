from __future__ import annotations


def should_prepare_full_vault_video(plaintext_size: int, threshold_bytes: int) -> bool:
    if threshold_bytes <= 0:
        return False
    return plaintext_size >= threshold_bytes


def should_stream_vault_video(is_streamable: bool, plaintext_size: int, threshold_bytes: int) -> bool:
    return bool(is_streamable) and not should_prepare_full_vault_video(plaintext_size, threshold_bytes)


def parse_http_byte_range(range_header: str | None, total_size: int) -> tuple[int, int, bool]:
    if total_size <= 0:
        return 0, -1, False

    value = str(range_header or "").strip()
    if not value:
        return 0, total_size - 1, False
    if not value.startswith("bytes="):
        return -1, -1, False

    requested = value[6:].split(",", 1)[0].strip()
    if "-" not in requested:
        return -1, -1, False

    left, right = requested.split("-", 1)
    try:
        if left:
            start = int(left)
            end = int(right) if right else total_size - 1
        else:
            suffix = int(right)
            if suffix <= 0:
                return -1, -1, False
            start = max(0, total_size - suffix)
            end = total_size - 1
    except ValueError:
        return -1, -1, False

    if start < 0 or start >= total_size:
        return -1, -1, False
    end = min(max(start, end), total_size - 1)
    return start, end, True
