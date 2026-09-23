import unittest
from io import BytesIO
from tempfile import TemporaryDirectory
from pathlib import Path

from src.vault_crypto import (
    VAULT_MAGIC,
    VAULT_V2_MAGIC,
    VAULT_V3_MAGIC,
    VaultV2RangeReader,
    VaultV3RangeReader,
    decrypt_vault_bytes,
    decrypt_vault_file_prefix_unverified,
    decrypt_vault_file_to_stream,
    decrypt_vault_v2_file_to_stream,
    decrypt_vault_v2_range,
    decrypt_vault_v3_range,
    convert_vault_file_to_v2,
    convert_vault_file_to_v3,
    encrypt_stream_to_vault_file,
    encrypt_stream_to_vault_file_v2,
    encrypt_stream_to_vault_file_v3,
    encrypt_vault_bytes,
    read_vault_v2_header,
    read_vault_v3_header,
    vault_plaintext_size,
)


class VaultCryptoTests(unittest.TestCase):
    def test_encrypt_roundtrip(self) -> None:
        plaintext = b"private video bytes"
        secret = "314159265"
        blob = encrypt_vault_bytes(plaintext, secret)
        self.assertTrue(blob.startswith(VAULT_MAGIC))
        self.assertEqual(decrypt_vault_bytes(blob, secret), plaintext)

    def test_encrypt_uses_random_nonce(self) -> None:
        plaintext = b"same payload"
        secret = "314159265"
        first = encrypt_vault_bytes(plaintext, secret)
        second = encrypt_vault_bytes(plaintext, secret)
        self.assertNotEqual(first, second)

    def test_decrypt_rejects_modified_blob(self) -> None:
        plaintext = b"secret"
        secret = "314159265"
        blob = bytearray(encrypt_vault_bytes(plaintext, secret))
        blob[-1] ^= 0x01
        with self.assertRaisesRegex(ValueError, "integrity verification"):
            decrypt_vault_bytes(bytes(blob), secret)

    def test_decrypt_prefix_reads_only_requested_plaintext(self) -> None:
        plaintext = (b"video-header" * 1024) + b"rest-of-file"
        secret = "314159265"
        blob = encrypt_vault_bytes(plaintext, secret)
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sample.dvlt"
            path.write_bytes(blob)
            prefix = decrypt_vault_file_prefix_unverified(path, secret, 4096)
        self.assertEqual(prefix, plaintext[:4096])

    def test_stream_encrypt_roundtrip(self) -> None:
        plaintext = (b"video bytes" * 200_000) + b"tail"
        secret = "314159265"
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sample.dvlt"
            written = encrypt_stream_to_vault_file(BytesIO(plaintext), path, secret, chunk_size=8192)
            self.assertEqual(written, len(plaintext))
            self.assertEqual(vault_plaintext_size(path), len(plaintext))
            output = BytesIO()
            read_back = decrypt_vault_file_to_stream(path, secret, output, chunk_size=4096)
        self.assertEqual(read_back, len(plaintext))
        self.assertEqual(output.getvalue(), plaintext)

    def test_v2_stream_encrypt_roundtrip(self) -> None:
        plaintext = (b"video bytes" * 200_000) + b"tail"
        secret = "314159265"
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sample.dvlt2"
            written = encrypt_stream_to_vault_file_v2(BytesIO(plaintext), path, secret, chunk_size=8192)
            self.assertEqual(written, len(plaintext))
            self.assertTrue(path.read_bytes().startswith(VAULT_V2_MAGIC))
            self.assertEqual(vault_plaintext_size(path), len(plaintext))
            output = BytesIO()
            read_back = decrypt_vault_v2_file_to_stream(path, secret, output, chunk_size=4096)
        self.assertEqual(read_back, len(plaintext))
        self.assertEqual(output.getvalue(), plaintext)

    def test_v2_range_decrypts_only_requested_bytes(self) -> None:
        plaintext = bytes((index % 251 for index in range(100_000)))
        secret = "314159265"
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sample.dvlt2"
            encrypt_stream_to_vault_file_v2(BytesIO(plaintext), path, secret, chunk_size=4096)
            header = read_vault_v2_header(path)
            chunk_start = 4096 - 17
            chunk_length = 4096 + 73
            partial = decrypt_vault_v2_range(path, secret, chunk_start, chunk_length)
        self.assertEqual(header["plaintext_size"], len(plaintext))
        self.assertEqual(header["chunk_size"], 4096)
        self.assertEqual(partial, plaintext[chunk_start : chunk_start + chunk_length])

    def test_v3_range_decrypts_only_requested_bytes(self) -> None:
        plaintext = bytes((index % 251 for index in range(100_000)))
        secret = "314159265"
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sample.dvlt3"
            encrypt_stream_to_vault_file_v3(BytesIO(plaintext), path, secret, chunk_size=4096)
            header = read_vault_v3_header(path)
            chunk_start = 4096 - 17
            chunk_length = 4096 + 73
            partial = decrypt_vault_v3_range(path, secret, chunk_start, chunk_length)
            self.assertTrue(path.read_bytes().startswith(VAULT_V3_MAGIC))
            self.assertEqual(vault_plaintext_size(path), len(plaintext))
        self.assertEqual(header["plaintext_size"], len(plaintext))
        self.assertEqual(header["chunk_size"], 4096)
        self.assertEqual(partial, plaintext[chunk_start : chunk_start + chunk_length])

    def test_v2_range_reader_reuses_cached_chunks(self) -> None:
        plaintext = bytes((index % 199 for index in range(40_000)))
        secret = "314159265"
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sample.dvlt2"
            encrypt_stream_to_vault_file_v2(BytesIO(plaintext), path, secret, chunk_size=4096)
            with VaultV2RangeReader(path, secret, cache_chunks=2) as reader:
                first = reader.read_range(100, 2000)
                second = reader.read_range(120, 1000)
        self.assertEqual(first, plaintext[100:2100])
        self.assertEqual(second, plaintext[120:1120])

    def test_v2_range_reader_prefetches_future_chunks(self) -> None:
        plaintext = bytes((index % 211 for index in range(40_000)))
        secret = "314159265"
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sample.dvlt2"
            encrypt_stream_to_vault_file_v2(BytesIO(plaintext), path, secret, chunk_size=4096)
            with VaultV2RangeReader(path, secret, cache_chunks=6) as reader:
                prefetched = reader.prefetch_range(4096 * 3, 4096 * 2)
                misses_after_prefetch = reader.cache_misses
                chunk = reader.read_range(4096 * 3, 4096)
        self.assertEqual(prefetched, 2)
        self.assertEqual(misses_after_prefetch, 2)
        self.assertEqual(chunk, plaintext[4096 * 3 : 4096 * 4])

    def test_v2_range_reader_head_and_tail_warmup_serves_from_cache(self) -> None:
        # Mirrors _warm_vault_stream_cache: warming the head + tail must let the
        # player's first metadata/seek reads hit decrypted bytes (no new misses).
        chunk_size = 4096
        plaintext = bytes((index % 251 for index in range(40_000)))
        secret = "314159265"
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sample.dvlt2"
            encrypt_stream_to_vault_file_v2(BytesIO(plaintext), path, secret, chunk_size=chunk_size)
            with VaultV2RangeReader(path, secret, cache_chunks=64) as reader:
                total = reader.plaintext_size
                head_len = chunk_size * 2
                tail_len = chunk_size * 2
                tail_start = total - tail_len
                reader.prefetch_range(0, head_len)
                reader.prefetch_range(tail_start, tail_len)
                misses_after_warm = reader.cache_misses
                head_bytes = reader.read_range(0, head_len)
                tail_bytes = reader.read_range(tail_start, tail_len)
                # No additional decryption happened for the warmed regions.
                self.assertEqual(reader.cache_misses, misses_after_warm)
                self.assertGreater(reader.cache_hits, 0)
        self.assertEqual(head_bytes, plaintext[:head_len])
        self.assertEqual(tail_bytes, plaintext[tail_start:])

    def test_v3_range_reader_reuses_cached_chunks(self) -> None:
        plaintext = bytes((index % 223 for index in range(40_000)))
        secret = "314159265"
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sample.dvlt3"
            encrypt_stream_to_vault_file_v3(BytesIO(plaintext), path, secret, chunk_size=4096)
            with VaultV3RangeReader(path, secret, cache_chunks=2) as reader:
                first = reader.read_range(100, 2000)
                second = reader.read_range(120, 1000)
        self.assertEqual(first, plaintext[100:2100])
        self.assertEqual(second, plaintext[120:1120])

    def test_v2_rejects_modified_chunk(self) -> None:
        plaintext = b"secret-video" * 1000
        secret = "314159265"
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sample.dvlt2"
            encrypt_stream_to_vault_file_v2(BytesIO(plaintext), path, secret, chunk_size=1024)
            blob = bytearray(path.read_bytes())
            blob[-1] ^= 0x01
            path.write_bytes(blob)
            with self.assertRaisesRegex(ValueError, "integrity verification"):
                decrypt_vault_v2_range(path, secret, len(plaintext) - 64, 64)

    def test_convert_v1_file_to_v2(self) -> None:
        plaintext = (b"legacy-video" * 20_000) + b"tail"
        secret = "314159265"
        with TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "legacy.dvlt"
            target = Path(temp_dir) / "converted.dvlt2"
            encrypt_stream_to_vault_file(BytesIO(plaintext), source, secret, chunk_size=4096)
            converted = convert_vault_file_to_v2(source, target, secret, chunk_size=8192)
            read_back = decrypt_vault_v2_range(target, secret, 0, len(plaintext))
        self.assertEqual(converted, len(plaintext))
        self.assertEqual(read_back, plaintext)

    def test_convert_v1_file_to_v3(self) -> None:
        plaintext = (b"legacy-video" * 20_000) + b"tail"
        secret = "314159265"
        with TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "legacy.dvlt"
            target = Path(temp_dir) / "converted.dvlt3"
            encrypt_stream_to_vault_file(BytesIO(plaintext), source, secret, chunk_size=4096)
            converted = convert_vault_file_to_v3(source, target, secret, chunk_size=8192)
            read_back = decrypt_vault_v3_range(target, secret, 0, len(plaintext))
        self.assertEqual(converted, len(plaintext))
        self.assertEqual(read_back, plaintext)

    def test_convert_v2_file_to_v3(self) -> None:
        plaintext = (b"v2-video" * 20_000) + b"tail"
        secret = "314159265"
        with TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "legacy.dvlt2"
            target = Path(temp_dir) / "converted.dvlt3"
            encrypt_stream_to_vault_file_v2(BytesIO(plaintext), source, secret, chunk_size=8192)
            converted = convert_vault_file_to_v3(source, target, secret, chunk_size=4096)
            read_back = decrypt_vault_v3_range(target, secret, 0, len(plaintext))
            header = read_vault_v3_header(target)
        self.assertEqual(converted, len(plaintext))
        self.assertEqual(header["chunk_size"], 4096)
        self.assertEqual(read_back, plaintext)


if __name__ == "__main__":
    unittest.main()
