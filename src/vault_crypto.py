from __future__ import annotations

import hashlib
import hmac
import os
import struct
import threading
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path


VAULT_MAGIC = b"DVLT1"
VAULT_V2_MAGIC = b"DVLT2"
VAULT_V3_MAGIC = b"DVLT3"
_NONCE_SIZE = 16
_TAG_SIZE = 32
_KEY_SALT = b"downloadvisual-vault-v1"
_PBKDF2_ROUNDS = 200_000
_CHUNKED_HEADER_STRUCT = struct.Struct(">5s16sIQI")
_CHUNKED_HEADER_SIZE = _CHUNKED_HEADER_STRUCT.size
DEFAULT_V2_CHUNK_SIZE = 1024 * 1024
DEFAULT_V3_CHUNK_SIZE = 256 * 1024


@lru_cache(maxsize=4)
def _derive_master_key(secret: str) -> bytes:
    return hashlib.pbkdf2_hmac(
        "sha256",
        secret.encode("utf-8"),
        _KEY_SALT,
        _PBKDF2_ROUNDS,
        dklen=32,
    )


def _derive_subkey(master_key: bytes, label: bytes, nonce: bytes) -> bytes:
    return hmac.new(master_key, label + nonce, hashlib.sha256).digest()


def _xor_stream(data: bytes, stream_key: bytes, nonce: bytes) -> bytes:
    return _xor_stream_at_offset(data, stream_key, nonce, 0)


def _xor_bytes(data: bytes, key_stream: bytes) -> bytes:
    if len(data) != len(key_stream):
        raise ValueError("XOR inputs must have the same length.")
    if not data:
        return b""
    return (
        int.from_bytes(data, "big")
        ^ int.from_bytes(key_stream, "big")
    ).to_bytes(len(data), "big")


def _xor_stream_at_offset(data: bytes, stream_key: bytes, nonce: bytes, offset: int) -> bytes:
    output = bytearray()
    block_size = hashlib.sha256().digest_size
    counter = max(0, offset) // block_size
    skip = max(0, offset) % block_size
    while len(output) < len(data) + skip:
        block = hmac.new(
            stream_key,
            nonce + counter.to_bytes(4, "big"),
            hashlib.sha256,
        ).digest()
        output.extend(block)
        counter += 1
    key_stream = output[skip : skip + len(data)]
    return _xor_bytes(data, key_stream)


def _xor_shake_chunk(data: bytes, stream_key: bytes, nonce: bytes, chunk_index: int, plain_offset: int) -> bytes:
    seed = (
        stream_key
        + nonce
        + chunk_index.to_bytes(4, "big")
        + plain_offset.to_bytes(8, "big")
    )
    key_stream = hashlib.shake_256(seed).digest(len(data))
    return _xor_bytes(data, key_stream)


def encrypt_vault_bytes(data: bytes, secret: str) -> bytes:
    master_key = _derive_master_key(secret)
    nonce = os.urandom(_NONCE_SIZE)
    stream_key = _derive_subkey(master_key, b"enc:", nonce)
    mac_key = _derive_subkey(master_key, b"mac:", nonce)
    ciphertext = _xor_stream(data, stream_key, nonce)
    tag = hmac.new(mac_key, VAULT_MAGIC + nonce + ciphertext, hashlib.sha256).digest()
    return VAULT_MAGIC + nonce + tag + ciphertext


def encrypt_stream_to_vault_file(input_file, output_path: str | Path, secret: str, chunk_size: int = 1024 * 1024, progress=None) -> int:
    master_key = _derive_master_key(secret)
    nonce = os.urandom(_NONCE_SIZE)
    stream_key = _derive_subkey(master_key, b"enc:", nonce)
    mac_key = _derive_subkey(master_key, b"mac:", nonce)
    tag_offset = len(VAULT_MAGIC) + _NONCE_SIZE
    placeholder_tag = b"\x00" * _TAG_SIZE
    verifier = hmac.new(mac_key, VAULT_MAGIC + nonce, hashlib.sha256)
    written = 0

    with Path(output_path).open("wb") as output_file:
        output_file.write(VAULT_MAGIC)
        output_file.write(nonce)
        output_file.write(placeholder_tag)
        while True:
            chunk = input_file.read(chunk_size)
            if not chunk:
                break
            ciphertext = _xor_stream_at_offset(bytes(chunk), stream_key, nonce, written)
            output_file.write(ciphertext)
            verifier.update(ciphertext)
            written += len(chunk)
            if progress is not None:
                progress(written)
        tag = verifier.digest()
        output_file.seek(tag_offset)
        output_file.write(tag)
    return written


def _v2_chunk_count(plaintext_size: int, chunk_size: int) -> int:
    if plaintext_size <= 0:
        return 0
    return (plaintext_size + chunk_size - 1) // chunk_size


def _v2_chunk_plain_size(plaintext_size: int, chunk_size: int, chunk_index: int) -> int:
    remaining = max(0, plaintext_size - (chunk_index * chunk_size))
    return min(chunk_size, remaining)


def _v2_chunk_file_offset(chunk_size: int, chunk_index: int) -> int:
    return _CHUNKED_HEADER_SIZE + chunk_index * (_TAG_SIZE + chunk_size)


def _v2_chunk_tag(mac_key: bytes, nonce: bytes, chunk_index: int, plain_offset: int, plain_size: int, ciphertext: bytes) -> bytes:
    metadata = (
        VAULT_V2_MAGIC
        + nonce
        + chunk_index.to_bytes(4, "big")
        + plain_offset.to_bytes(8, "big")
        + plain_size.to_bytes(4, "big")
    )
    return hmac.new(mac_key, metadata + ciphertext, hashlib.sha256).digest()


def _v3_chunk_tag(mac_key: bytes, nonce: bytes, chunk_index: int, plain_offset: int, plain_size: int, ciphertext: bytes) -> bytes:
    metadata = (
        VAULT_V3_MAGIC
        + nonce
        + chunk_index.to_bytes(4, "big")
        + plain_offset.to_bytes(8, "big")
        + plain_size.to_bytes(4, "big")
    )
    return hmac.new(mac_key, metadata + ciphertext, hashlib.sha256).digest()


def encrypt_stream_to_vault_file_v2(
    input_file,
    output_path: str | Path,
    secret: str,
    chunk_size: int = DEFAULT_V2_CHUNK_SIZE,
    progress=None,
) -> int:
    if chunk_size <= 0:
        raise ValueError("Vault chunk size must be positive.")

    master_key = _derive_master_key(secret)
    nonce = os.urandom(_NONCE_SIZE)
    stream_key = _derive_subkey(master_key, b"enc2:", nonce)
    mac_key = _derive_subkey(master_key, b"mac2:", nonce)
    written = 0
    chunk_index = 0

    with Path(output_path).open("wb") as output_file:
        output_file.write(_CHUNKED_HEADER_STRUCT.pack(VAULT_V2_MAGIC, nonce, chunk_size, 0, 0))
        while True:
            chunk = input_file.read(chunk_size)
            if not chunk:
                break
            plain_size = len(chunk)
            ciphertext = _xor_stream_at_offset(bytes(chunk), stream_key, nonce, written)
            tag = _v2_chunk_tag(mac_key, nonce, chunk_index, written, plain_size, ciphertext)
            output_file.write(tag)
            output_file.write(ciphertext)
            written += plain_size
            chunk_index += 1
            if progress is not None:
                progress(written)
        output_file.seek(0)
        output_file.write(_CHUNKED_HEADER_STRUCT.pack(VAULT_V2_MAGIC, nonce, chunk_size, written, chunk_index))
    return written


def encrypt_stream_to_vault_file_v3(
    input_file,
    output_path: str | Path,
    secret: str,
    chunk_size: int = DEFAULT_V3_CHUNK_SIZE,
    progress=None,
) -> int:
    if chunk_size <= 0:
        raise ValueError("Vault chunk size must be positive.")

    master_key = _derive_master_key(secret)
    nonce = os.urandom(_NONCE_SIZE)
    stream_key = _derive_subkey(master_key, b"enc3:", nonce)
    mac_key = _derive_subkey(master_key, b"mac3:", nonce)
    written = 0
    chunk_index = 0

    with Path(output_path).open("wb") as output_file:
        output_file.write(_CHUNKED_HEADER_STRUCT.pack(VAULT_V3_MAGIC, nonce, chunk_size, 0, 0))
        while True:
            chunk = input_file.read(chunk_size)
            if not chunk:
                break
            plain_size = len(chunk)
            ciphertext = _xor_shake_chunk(bytes(chunk), stream_key, nonce, chunk_index, written)
            tag = _v3_chunk_tag(mac_key, nonce, chunk_index, written, plain_size, ciphertext)
            output_file.write(tag)
            output_file.write(ciphertext)
            written += plain_size
            chunk_index += 1
            if progress is not None:
                progress(written)
        output_file.seek(0)
        output_file.write(_CHUNKED_HEADER_STRUCT.pack(VAULT_V3_MAGIC, nonce, chunk_size, written, chunk_index))
    return written


def _read_chunked_vault_header(path: str | Path, expected_magic: bytes) -> dict:
    with Path(path).open("rb") as source:
        header = source.read(_CHUNKED_HEADER_SIZE)
    version = expected_magic.decode("ascii", errors="ignore").lower()
    if len(header) < _CHUNKED_HEADER_SIZE:
        raise ValueError(f"Vault {version} blob is too short.")
    magic, nonce, chunk_size, plaintext_size, chunk_count = _CHUNKED_HEADER_STRUCT.unpack(header)
    if magic != expected_magic:
        raise ValueError(f"Vault {version} blob header is invalid.")
    if chunk_size <= 0:
        raise ValueError(f"Vault {version} chunk size is invalid.")
    expected_chunks = _v2_chunk_count(plaintext_size, chunk_size)
    if chunk_count != expected_chunks:
        raise ValueError(f"Vault {version} chunk count is invalid.")
    return {
        "nonce": nonce,
        "chunk_size": chunk_size,
        "plaintext_size": plaintext_size,
        "chunk_count": chunk_count,
    }


def read_vault_v2_header(path: str | Path) -> dict:
    return _read_chunked_vault_header(path, VAULT_V2_MAGIC)


def read_vault_v3_header(path: str | Path) -> dict:
    return _read_chunked_vault_header(path, VAULT_V3_MAGIC)


class _ChunkedVaultRangeReader:
    magic = b""
    enc_label = b""
    mac_label = b""

    def __init__(self, path: str | Path, secret: str, *, cache_chunks: int = 24):
        self.path = Path(path)
        self.header = _read_chunked_vault_header(self.path, self.magic)
        self.nonce = bytes(self.header["nonce"])
        self.chunk_size = int(self.header["chunk_size"])
        self.plaintext_size = int(self.header["plaintext_size"])
        self.chunk_count = int(self.header["chunk_count"])
        master_key = _derive_master_key(secret)
        self.stream_key = _derive_subkey(master_key, self.enc_label, self.nonce)
        self.mac_key = _derive_subkey(master_key, self.mac_label, self.nonce)
        self.cache_chunks = max(0, cache_chunks)
        self._cache: OrderedDict[int, bytes] = OrderedDict()
        self._lock = threading.RLock()
        self._prefetch_lock = threading.Lock()
        self._source = self.path.open("rb")
        self.cache_hits = 0
        self.cache_misses = 0
        self.chunks_decrypted = 0
        self.bytes_decrypted = 0

    def close(self) -> None:
        with self._lock:
            try:
                self._source.close()
            except OSError:
                pass

    def __enter__(self):
        return self

    def __exit__(self, _exc_type, _exc, _tb) -> None:
        self.close()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass

    def read_range(self, start: int, length: int) -> bytes:
        if length <= 0 or self.plaintext_size <= 0:
            return b""
        start = max(0, min(start, self.plaintext_size))
        end = max(start, min(start + length, self.plaintext_size))
        if end <= start:
            return b""

        first_chunk = start // self.chunk_size
        last_chunk = (end - 1) // self.chunk_size
        output = bytearray()
        for chunk_index in range(first_chunk, last_chunk + 1):
            plain_offset = chunk_index * self.chunk_size
            chunk = self._read_chunk(chunk_index)
            slice_start = max(start, plain_offset) - plain_offset
            slice_end = min(end, plain_offset + len(chunk)) - plain_offset
            output.extend(chunk[slice_start:slice_end])
        return bytes(output)

    def prefetch_range(self, start: int, length: int) -> int:
        if length <= 0 or self.plaintext_size <= 0:
            return 0
        start = max(0, min(start, self.plaintext_size))
        end = max(start, min(start + length, self.plaintext_size))
        if end <= start:
            return 0
        if not self._prefetch_lock.acquire(blocking=False):
            return 0
        try:
            first_chunk = start // self.chunk_size
            last_chunk = (end - 1) // self.chunk_size
            prefetched = 0
            for chunk_index in range(first_chunk, last_chunk + 1):
                with self._lock:
                    cached = chunk_index in self._cache
                if cached:
                    continue
                self._read_chunk(chunk_index)
                prefetched += 1
            return prefetched
        finally:
            self._prefetch_lock.release()

    def _read_chunk(self, chunk_index: int) -> bytes:
        with self._lock:
            cached = self._cache.get(chunk_index)
            if cached is not None:
                self.cache_hits += 1
                self._cache.move_to_end(chunk_index)
                return cached
            self.cache_misses += 1

        plain_offset = chunk_index * self.chunk_size
        plain_size = _v2_chunk_plain_size(self.plaintext_size, self.chunk_size, chunk_index)
        file_offset = _v2_chunk_file_offset(self.chunk_size, chunk_index)
        with self._lock:
            self._source.seek(file_offset)
            expected_tag = self._source.read(_TAG_SIZE)
            ciphertext = self._source.read(plain_size)
        if len(expected_tag) != _TAG_SIZE or len(ciphertext) != plain_size:
            raise ValueError("Vault v2 chunk is truncated.")
        actual_tag = self._chunk_tag(chunk_index, plain_offset, plain_size, ciphertext)
        if not hmac.compare_digest(expected_tag, actual_tag):
            raise ValueError("Vault chunk failed integrity verification.")
        plaintext = self._decrypt_chunk(ciphertext, chunk_index, plain_offset)

        if self.cache_chunks > 0:
            with self._lock:
                self._cache[chunk_index] = plaintext
                self._cache.move_to_end(chunk_index)
                self.chunks_decrypted += 1
                self.bytes_decrypted += len(plaintext)
                while len(self._cache) > self.cache_chunks:
                    self._cache.popitem(last=False)
        else:
            with self._lock:
                self.chunks_decrypted += 1
                self.bytes_decrypted += len(plaintext)
        return plaintext

    def _chunk_tag(self, chunk_index: int, plain_offset: int, plain_size: int, ciphertext: bytes) -> bytes:
        raise NotImplementedError

    def _decrypt_chunk(self, ciphertext: bytes, chunk_index: int, plain_offset: int) -> bytes:
        raise NotImplementedError


class VaultV2RangeReader(_ChunkedVaultRangeReader):
    magic = VAULT_V2_MAGIC
    enc_label = b"enc2:"
    mac_label = b"mac2:"

    def _chunk_tag(self, chunk_index: int, plain_offset: int, plain_size: int, ciphertext: bytes) -> bytes:
        return _v2_chunk_tag(self.mac_key, self.nonce, chunk_index, plain_offset, plain_size, ciphertext)

    def _decrypt_chunk(self, ciphertext: bytes, chunk_index: int, plain_offset: int) -> bytes:
        return _xor_stream_at_offset(ciphertext, self.stream_key, self.nonce, plain_offset)


class VaultV3RangeReader(_ChunkedVaultRangeReader):
    magic = VAULT_V3_MAGIC
    enc_label = b"enc3:"
    mac_label = b"mac3:"

    def _chunk_tag(self, chunk_index: int, plain_offset: int, plain_size: int, ciphertext: bytes) -> bytes:
        return _v3_chunk_tag(self.mac_key, self.nonce, chunk_index, plain_offset, plain_size, ciphertext)

    def _decrypt_chunk(self, ciphertext: bytes, chunk_index: int, plain_offset: int) -> bytes:
        return _xor_shake_chunk(ciphertext, self.stream_key, self.nonce, chunk_index, plain_offset)


def is_vault_v2_file(path: str | Path) -> bool:
    try:
        with Path(path).open("rb") as source:
            return source.read(len(VAULT_V2_MAGIC)) == VAULT_V2_MAGIC
    except OSError:
        return False


def is_vault_v3_file(path: str | Path) -> bool:
    try:
        with Path(path).open("rb") as source:
            return source.read(len(VAULT_V3_MAGIC)) == VAULT_V3_MAGIC
    except OSError:
        return False


def vault_file_format(path: str | Path) -> str:
    try:
        with Path(path).open("rb") as source:
            magic = source.read(len(VAULT_MAGIC))
    except OSError:
        return ""
    if magic == VAULT_V3_MAGIC:
        return "v3"
    if magic == VAULT_V2_MAGIC:
        return "v2"
    if magic == VAULT_MAGIC:
        return "v1"
    return ""


def vault_plaintext_size(path: str | Path) -> int:
    vault_path = Path(path)
    detected = vault_file_format(vault_path)
    if detected == "v3":
        return int(read_vault_v3_header(vault_path)["plaintext_size"])
    if detected == "v2":
        return int(read_vault_v2_header(vault_path)["plaintext_size"])
    if detected == "v1":
        header_size = len(VAULT_MAGIC) + _NONCE_SIZE + _TAG_SIZE
        plaintext_size = vault_path.stat().st_size - header_size
        if plaintext_size < 0:
            raise ValueError("Vault blob is too short.")
        return plaintext_size
    raise ValueError("Vault file format is unknown.")


def open_vault_range_reader(path: str | Path, secret: str, *, cache_chunks: int = 24):
    detected = vault_file_format(path)
    if detected == "v3":
        return VaultV3RangeReader(path, secret, cache_chunks=cache_chunks)
    if detected == "v2":
        return VaultV2RangeReader(path, secret, cache_chunks=cache_chunks)
    raise ValueError("Vault file is not a streamable chunked blob.")


def decrypt_vault_v2_range(path: str | Path, secret: str, start: int, length: int) -> bytes:
    return VaultV2RangeReader(path, secret, cache_chunks=0).read_range(start, length)


def decrypt_vault_v3_range(path: str | Path, secret: str, start: int, length: int) -> bytes:
    return VaultV3RangeReader(path, secret, cache_chunks=0).read_range(start, length)


def decrypt_vault_v2_file_to_stream(path: str | Path, secret: str, output_file, chunk_size: int = 1024 * 1024, progress=None) -> int:
    written = 0
    with VaultV2RangeReader(path, secret, cache_chunks=2) as reader:
        plaintext_size = reader.plaintext_size
        while written < plaintext_size:
            read_size = min(chunk_size, plaintext_size - written)
            output_file.write(reader.read_range(written, read_size))
            written += read_size
            if progress is not None:
                progress(written)
    return written


def decrypt_vault_v3_file_to_stream(path: str | Path, secret: str, output_file, chunk_size: int = DEFAULT_V3_CHUNK_SIZE, progress=None) -> int:
    written = 0
    with VaultV3RangeReader(path, secret, cache_chunks=2) as reader:
        plaintext_size = reader.plaintext_size
        while written < plaintext_size:
            read_size = min(chunk_size, plaintext_size - written)
            output_file.write(reader.read_range(written, read_size))
            written += read_size
            if progress is not None:
                progress(written)
    return written


def decrypt_chunked_vault_file_to_stream(path: str | Path, secret: str, output_file, chunk_size: int = DEFAULT_V3_CHUNK_SIZE, progress=None) -> int:
    detected = vault_file_format(path)
    if detected == "v3":
        return decrypt_vault_v3_file_to_stream(path, secret, output_file, chunk_size=chunk_size, progress=progress)
    if detected == "v2":
        return decrypt_vault_v2_file_to_stream(path, secret, output_file, chunk_size=chunk_size, progress=progress)
    raise ValueError("Vault file is not a streamable chunked blob.")


def _write_plain_reader_to_v3(reader, output_path: str | Path, secret: str, chunk_size: int, progress=None) -> int:
    if chunk_size <= 0:
        raise ValueError("Vault chunk size must be positive.")
    master_key = _derive_master_key(secret)
    nonce = os.urandom(_NONCE_SIZE)
    stream_key = _derive_subkey(master_key, b"enc3:", nonce)
    mac_key = _derive_subkey(master_key, b"mac3:", nonce)
    written = 0
    chunk_index = 0
    with Path(output_path).open("wb") as output:
        output.write(_CHUNKED_HEADER_STRUCT.pack(VAULT_V3_MAGIC, nonce, chunk_size, 0, 0))
        while written < reader.plaintext_size:
            read_size = min(chunk_size, reader.plaintext_size - written)
            plaintext = reader.read_range(written, read_size)
            plain_size = len(plaintext)
            if plain_size <= 0:
                break
            ciphertext = _xor_shake_chunk(plaintext, stream_key, nonce, chunk_index, written)
            tag = _v3_chunk_tag(mac_key, nonce, chunk_index, written, plain_size, ciphertext)
            output.write(tag)
            output.write(ciphertext)
            written += plain_size
            chunk_index += 1
            if progress is not None:
                progress(written)
        output.seek(0)
        output.write(_CHUNKED_HEADER_STRUCT.pack(VAULT_V3_MAGIC, nonce, chunk_size, written, chunk_index))
    return written


def convert_vault_file_to_v2(
    input_path: str | Path,
    output_path: str | Path,
    secret: str,
    output_secret: str | None = None,
    chunk_size: int = DEFAULT_V2_CHUNK_SIZE,
    progress=None,
) -> int:
    if chunk_size <= 0:
        raise ValueError("Vault chunk size must be positive.")

    source_path = Path(input_path)
    plaintext_size = source_path.stat().st_size - (len(VAULT_MAGIC) + _NONCE_SIZE + _TAG_SIZE)
    if plaintext_size < 0:
        raise ValueError("Vault blob is too short.")

    with source_path.open("rb") as source:
        header = source.read(len(VAULT_MAGIC) + _NONCE_SIZE + _TAG_SIZE)
        if len(header) < len(VAULT_MAGIC) + _NONCE_SIZE + _TAG_SIZE:
            raise ValueError("Vault blob is too short.")
        if not header.startswith(VAULT_MAGIC):
            raise ValueError("Vault blob header is invalid.")

        old_nonce_start = len(VAULT_MAGIC)
        old_nonce = header[old_nonce_start : old_nonce_start + _NONCE_SIZE]
        expected_old_tag = header[old_nonce_start + _NONCE_SIZE :]

        old_master_key = _derive_master_key(secret)
        old_mac_key = _derive_subkey(old_master_key, b"mac:", old_nonce)
        old_stream_key = _derive_subkey(old_master_key, b"enc:", old_nonce)
        old_verifier = hmac.new(old_mac_key, VAULT_MAGIC + old_nonce, hashlib.sha256)

        new_master_key = _derive_master_key(output_secret or secret)
        new_nonce = os.urandom(_NONCE_SIZE)
        new_stream_key = _derive_subkey(new_master_key, b"enc2:", new_nonce)
        new_mac_key = _derive_subkey(new_master_key, b"mac2:", new_nonce)

        written = 0
        chunk_index = 0
        with Path(output_path).open("wb") as output:
            output.write(_CHUNKED_HEADER_STRUCT.pack(VAULT_V2_MAGIC, new_nonce, chunk_size, 0, 0))
            while True:
                ciphertext = source.read(chunk_size)
                if not ciphertext:
                    break
                old_verifier.update(ciphertext)
                plain_size = len(ciphertext)
                plaintext = _xor_stream_at_offset(ciphertext, old_stream_key, old_nonce, written)
                new_ciphertext = _xor_stream_at_offset(plaintext, new_stream_key, new_nonce, written)
                new_tag = _v2_chunk_tag(new_mac_key, new_nonce, chunk_index, written, plain_size, new_ciphertext)
                output.write(new_tag)
                output.write(new_ciphertext)
                written += plain_size
                chunk_index += 1
                if progress is not None:
                    progress(written)
            if not hmac.compare_digest(expected_old_tag, old_verifier.digest()):
                raise ValueError("Vault blob failed integrity verification.")
            output.seek(0)
            output.write(_CHUNKED_HEADER_STRUCT.pack(VAULT_V2_MAGIC, new_nonce, chunk_size, written, chunk_index))
    return written


def convert_vault_file_to_v3(
    input_path: str | Path,
    output_path: str | Path,
    secret: str,
    output_secret: str | None = None,
    chunk_size: int = DEFAULT_V3_CHUNK_SIZE,
    progress=None,
) -> int:
    if chunk_size <= 0:
        raise ValueError("Vault chunk size must be positive.")

    source_path = Path(input_path)
    detected = vault_file_format(source_path)
    if detected in {"v2", "v3"}:
        with open_vault_range_reader(source_path, secret, cache_chunks=2) as reader:
            return _write_plain_reader_to_v3(reader, output_path, output_secret or secret, chunk_size, progress=progress)
    if detected != "v1":
        raise ValueError("Vault blob header is invalid.")

    plaintext_size = source_path.stat().st_size - (len(VAULT_MAGIC) + _NONCE_SIZE + _TAG_SIZE)
    if plaintext_size < 0:
        raise ValueError("Vault blob is too short.")

    with source_path.open("rb") as source:
        header = source.read(len(VAULT_MAGIC) + _NONCE_SIZE + _TAG_SIZE)
        if len(header) < len(VAULT_MAGIC) + _NONCE_SIZE + _TAG_SIZE:
            raise ValueError("Vault blob is too short.")
        if not header.startswith(VAULT_MAGIC):
            raise ValueError("Vault blob header is invalid.")

        old_nonce_start = len(VAULT_MAGIC)
        old_nonce = header[old_nonce_start : old_nonce_start + _NONCE_SIZE]
        expected_old_tag = header[old_nonce_start + _NONCE_SIZE :]

        old_master_key = _derive_master_key(secret)
        old_mac_key = _derive_subkey(old_master_key, b"mac:", old_nonce)
        old_stream_key = _derive_subkey(old_master_key, b"enc:", old_nonce)
        old_verifier = hmac.new(old_mac_key, VAULT_MAGIC + old_nonce, hashlib.sha256)

        new_master_key = _derive_master_key(output_secret or secret)
        new_nonce = os.urandom(_NONCE_SIZE)
        new_stream_key = _derive_subkey(new_master_key, b"enc3:", new_nonce)
        new_mac_key = _derive_subkey(new_master_key, b"mac3:", new_nonce)

        written = 0
        chunk_index = 0
        with Path(output_path).open("wb") as output:
            output.write(_CHUNKED_HEADER_STRUCT.pack(VAULT_V3_MAGIC, new_nonce, chunk_size, 0, 0))
            while True:
                ciphertext = source.read(chunk_size)
                if not ciphertext:
                    break
                old_verifier.update(ciphertext)
                plain_size = len(ciphertext)
                plaintext = _xor_stream_at_offset(ciphertext, old_stream_key, old_nonce, written)
                new_ciphertext = _xor_shake_chunk(plaintext, new_stream_key, new_nonce, chunk_index, written)
                new_tag = _v3_chunk_tag(new_mac_key, new_nonce, chunk_index, written, plain_size, new_ciphertext)
                output.write(new_tag)
                output.write(new_ciphertext)
                written += plain_size
                chunk_index += 1
                if progress is not None:
                    progress(written)
            if not hmac.compare_digest(expected_old_tag, old_verifier.digest()):
                raise ValueError("Vault blob failed integrity verification.")
            output.seek(0)
            output.write(_CHUNKED_HEADER_STRUCT.pack(VAULT_V3_MAGIC, new_nonce, chunk_size, written, chunk_index))
    return written


def decrypt_vault_bytes(blob: bytes, secret: str) -> bytes:
    if len(blob) < len(VAULT_MAGIC) + _NONCE_SIZE + _TAG_SIZE:
        raise ValueError("Vault blob is too short.")
    if not blob.startswith(VAULT_MAGIC):
        raise ValueError("Vault blob header is invalid.")

    offset = len(VAULT_MAGIC)
    nonce = blob[offset : offset + _NONCE_SIZE]
    offset += _NONCE_SIZE
    expected_tag = blob[offset : offset + _TAG_SIZE]
    ciphertext = blob[offset + _TAG_SIZE :]

    master_key = _derive_master_key(secret)
    stream_key = _derive_subkey(master_key, b"enc:", nonce)
    mac_key = _derive_subkey(master_key, b"mac:", nonce)
    actual_tag = hmac.new(mac_key, VAULT_MAGIC + nonce + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(expected_tag, actual_tag):
        raise ValueError("Vault blob failed integrity verification.")
    return _xor_stream(ciphertext, stream_key, nonce)


def decrypt_vault_file_prefix_unverified(path: str | Path, secret: str, plaintext_bytes: int) -> bytes:
    """Decrypt only the first bytes of a vault file for thumbnail extraction.

    This intentionally cannot verify the full HMAC tag because verification
    needs the complete ciphertext. Use only for non-authoritative previews.
    Full open/export paths must continue using decrypt_vault_bytes().
    """
    if plaintext_bytes <= 0:
        return b""

    header_size = len(VAULT_MAGIC) + _NONCE_SIZE + _TAG_SIZE
    with Path(path).open("rb") as source:
        header = source.read(header_size)
        if len(header) < header_size:
            raise ValueError("Vault blob is too short.")
        if not header.startswith(VAULT_MAGIC):
            raise ValueError("Vault blob header is invalid.")
        nonce_start = len(VAULT_MAGIC)
        nonce = header[nonce_start : nonce_start + _NONCE_SIZE]
        ciphertext_prefix = source.read(plaintext_bytes)

    master_key = _derive_master_key(secret)
    stream_key = _derive_subkey(master_key, b"enc:", nonce)
    return _xor_stream(ciphertext_prefix, stream_key, nonce)


def decrypt_vault_file_to_stream(
    path: str | Path,
    secret: str,
    output_file,
    chunk_size: int = 1024 * 1024,
    progress=None,
    verify_progress=None,
) -> int:
    vault_path = Path(path)
    header_size = len(VAULT_MAGIC) + _NONCE_SIZE + _TAG_SIZE
    written = 0
    with vault_path.open("rb") as source:
        header = source.read(header_size)
        if len(header) < header_size:
            raise ValueError("Vault blob is too short.")
        if not header.startswith(VAULT_MAGIC):
            raise ValueError("Vault blob header is invalid.")

        nonce_start = len(VAULT_MAGIC)
        nonce = header[nonce_start : nonce_start + _NONCE_SIZE]
        tag_start = nonce_start + _NONCE_SIZE
        expected_tag = header[tag_start : tag_start + _TAG_SIZE]

        master_key = _derive_master_key(secret)
        mac_key = _derive_subkey(master_key, b"mac:", nonce)
        stream_key = _derive_subkey(master_key, b"enc:", nonce)
        verifier = hmac.new(mac_key, VAULT_MAGIC + nonce, hashlib.sha256)
        while True:
            chunk = source.read(chunk_size)
            if not chunk:
                break
            verifier.update(chunk)
            if verify_progress is not None and progress is None:
                verify_progress(source.tell() - header_size)
            plaintext = _xor_stream_at_offset(chunk, stream_key, nonce, written)
            output_file.write(plaintext)
            written += len(plaintext)
            if progress is not None:
                progress(written)
        if not hmac.compare_digest(expected_tag, verifier.digest()):
            raise ValueError("Vault blob failed integrity verification.")
    return written


def clear_vault_key_cache() -> None:
    _derive_master_key.cache_clear()
