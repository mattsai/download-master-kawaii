package org.narumero.downloadvisualalt.vault;

import java.io.Closeable;
import java.io.File;
import java.io.IOException;
import java.io.RandomAccessFile;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.Map;

import javax.crypto.Mac;
import javax.crypto.SecretKeyFactory;
import javax.crypto.spec.PBEKeySpec;
import javax.crypto.spec.SecretKeySpec;

/**
 * Native range reader for the chunked vault formats (DVLT2 and DVLT3).
 *
 * Both formats share the same 37-byte header and per-chunk layout
 * (32-byte HMAC tag followed by ciphertext). They differ only in the
 * keystream: DVLT3 uses SHAKE256, DVLT2 uses an HMAC-SHA256 counter
 * stream. Decrypting on the Java side avoids the Python GIL, which is the
 * real bottleneck when streaming large vault videos to an external player.
 */
final class VaultChunkedReader implements Closeable {
    private static final byte[] KEY_SALT = "downloadvisual-vault-v1".getBytes(StandardCharsets.UTF_8);
    private static final byte[] V2_MAGIC = "DVLT2".getBytes(StandardCharsets.US_ASCII);
    private static final byte[] V3_MAGIC = "DVLT3".getBytes(StandardCharsets.US_ASCII);
    private static final int PBKDF2_ROUNDS = 200000;
    private static final int HEADER_SIZE = 37;
    private static final int TAG_SIZE = 32;
    private static final int KEYSTREAM_BLOCK_SIZE = 32;
    private static final int CACHE_CHUNKS = 256;
    private final RandomAccessFile file;
    private final byte[] magic;
    private final boolean isV3;
    private final byte[] nonce;
    private final byte[] streamKey;
    private final byte[] macKey;
    private final int chunkSize;
    private final int chunkCount;
    private final LinkedHashMap<Integer, byte[]> cache;
    final long plaintextSize;

    VaultChunkedReader(String path, String secret) throws IOException, GeneralSecurityException {
        file = new RandomAccessFile(new File(path), "r");
        byte[] header = new byte[HEADER_SIZE];
        file.readFully(header);
        ByteBuffer buffer = ByteBuffer.wrap(header).order(ByteOrder.BIG_ENDIAN);
        byte[] readMagic = new byte[5];
        buffer.get(readMagic);
        String encLabel;
        String macLabel;
        if (Arrays.equals(readMagic, V3_MAGIC)) {
            magic = V3_MAGIC;
            isV3 = true;
            encLabel = "enc3:";
            macLabel = "mac3:";
        } else if (Arrays.equals(readMagic, V2_MAGIC)) {
            magic = V2_MAGIC;
            isV3 = false;
            encLabel = "enc2:";
            macLabel = "mac2:";
        } else {
            throw new IOException("Only DVLT2/DVLT3 are supported by the native provider.");
        }
        nonce = new byte[16];
        buffer.get(nonce);
        chunkSize = buffer.getInt();
        plaintextSize = buffer.getLong();
        chunkCount = buffer.getInt();
        if (chunkSize <= 0 || chunkCount != ((plaintextSize + chunkSize - 1) / chunkSize)) {
            throw new IOException("Invalid chunked vault header.");
        }
        byte[] masterKey = deriveMasterKey(secret);
        streamKey = hmac(masterKey, concat(encLabel.getBytes(StandardCharsets.US_ASCII), nonce));
        macKey = hmac(masterKey, concat(macLabel.getBytes(StandardCharsets.US_ASCII), nonce));
        cache = new LinkedHashMap<Integer, byte[]>(CACHE_CHUNKS, 0.75f, true) {
            @Override
            protected boolean removeEldestEntry(Map.Entry<Integer, byte[]> eldest) {
                return size() > CACHE_CHUNKS;
            }
        };
    }

    synchronized int read(long offset, int size, byte[] target) throws IOException, GeneralSecurityException {
        if (offset >= plaintextSize) {
            return 0;
        }
        int wanted = (int) Math.min(size, plaintextSize - offset);
        int copied = 0;
        while (copied < wanted) {
            long absolute = offset + copied;
            int chunkIndex = (int) (absolute / chunkSize);
            int inside = (int) (absolute % chunkSize);
            byte[] chunk = readChunk(chunkIndex);
            int take = Math.min(wanted - copied, chunk.length - inside);
            System.arraycopy(chunk, inside, target, copied, take);
            copied += take;
        }
        return copied;
    }

    int chunkSize() {
        return chunkSize;
    }

    @Override
    public synchronized void close() {
        try {
            file.close();
        } catch (IOException ignored) {
        }
    }

    private byte[] readChunk(int chunkIndex) throws IOException, GeneralSecurityException {
        byte[] cached = cache.get(chunkIndex);
        if (cached != null) {
            return cached;
        }
        long plainOffset = (long) chunkIndex * chunkSize;
        int plainSize = (int) Math.min(chunkSize, plaintextSize - plainOffset);
        long fileOffset = HEADER_SIZE + (long) chunkIndex * (TAG_SIZE + chunkSize);
        byte[] expectedTag = new byte[TAG_SIZE];
        byte[] ciphertext = new byte[plainSize];
        file.seek(fileOffset);
        file.readFully(expectedTag);
        file.readFully(ciphertext);
        byte[] actualTag = chunkTag(chunkIndex, plainOffset, plainSize, ciphertext);
        if (!constantTimeEquals(expectedTag, actualTag)) {
            throw new IOException("Vault chunk failed integrity verification.");
        }
        byte[] plaintext = xor(ciphertext, keyStream(chunkIndex, plainOffset, plainSize));
        cache.put(chunkIndex, plaintext);
        return plaintext;
    }

    private byte[] chunkTag(int chunkIndex, long plainOffset, int plainSize, byte[] ciphertext)
            throws GeneralSecurityException {
        ByteBuffer metadata = ByteBuffer.allocate(5 + 16 + 4 + 8 + 4).order(ByteOrder.BIG_ENDIAN);
        metadata.put(magic);
        metadata.put(nonce);
        metadata.putInt(chunkIndex);
        metadata.putLong(plainOffset);
        metadata.putInt(plainSize);
        return hmac(macKey, concat(metadata.array(), ciphertext));
    }

    private byte[] keyStream(int chunkIndex, long plainOffset, int plainSize) throws GeneralSecurityException {
        if (isV3) {
            return shakeKeyStream(chunkIndex, plainOffset, plainSize);
        }
        return hmacKeyStream(plainOffset, plainSize);
    }

    private byte[] shakeKeyStream(int chunkIndex, long plainOffset, int plainSize) {
        ByteBuffer suffix = ByteBuffer.allocate(16 + 4 + 8).order(ByteOrder.BIG_ENDIAN);
        suffix.put(nonce);
        suffix.putInt(chunkIndex);
        suffix.putLong(plainOffset);
        return Shake256.digest(concat(streamKey, suffix.array()), plainSize);
    }

    // Mirrors Python _xor_stream_at_offset: keystream blocks are
    // HMAC-SHA256(streamKey, nonce || counter) with a 4-byte big-endian
    // counter starting at plainOffset / 32.
    private byte[] hmacKeyStream(long plainOffset, int plainSize) throws GeneralSecurityException {
        long counter = plainOffset / KEYSTREAM_BLOCK_SIZE;
        int skip = (int) (plainOffset % KEYSTREAM_BLOCK_SIZE);
        int needed = plainSize + skip;
        int blocks = (needed + KEYSTREAM_BLOCK_SIZE - 1) / KEYSTREAM_BLOCK_SIZE;
        byte[] output = new byte[blocks * KEYSTREAM_BLOCK_SIZE];
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(streamKey, "HmacSHA256"));
        byte[] message = new byte[nonce.length + 4];
        System.arraycopy(nonce, 0, message, 0, nonce.length);
        for (int i = 0; i < blocks; i++) {
            long blockCounter = counter + i;
            int counterOffset = nonce.length;
            message[counterOffset] = (byte) ((blockCounter >>> 24) & 0xFF);
            message[counterOffset + 1] = (byte) ((blockCounter >>> 16) & 0xFF);
            message[counterOffset + 2] = (byte) ((blockCounter >>> 8) & 0xFF);
            message[counterOffset + 3] = (byte) (blockCounter & 0xFF);
            byte[] block = mac.doFinal(message);
            System.arraycopy(block, 0, output, i * KEYSTREAM_BLOCK_SIZE, KEYSTREAM_BLOCK_SIZE);
        }
        return Arrays.copyOfRange(output, skip, skip + plainSize);
    }

    private static byte[] deriveMasterKey(String secret) throws GeneralSecurityException {
        PBEKeySpec spec = new PBEKeySpec(secret.toCharArray(), KEY_SALT, PBKDF2_ROUNDS, 256);
        return SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).getEncoded();
    }

    private static byte[] hmac(byte[] key, byte[] data) throws GeneralSecurityException {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(key, "HmacSHA256"));
        return mac.doFinal(data);
    }

    private static byte[] concat(byte[] left, byte[] right) {
        byte[] output = new byte[left.length + right.length];
        System.arraycopy(left, 0, output, 0, left.length);
        System.arraycopy(right, 0, output, left.length, right.length);
        return output;
    }

    private static byte[] xor(byte[] left, byte[] right) {
        byte[] output = new byte[left.length];
        for (int i = 0; i < left.length; i++) {
            output[i] = (byte) (left[i] ^ right[i]);
        }
        return output;
    }

    private static boolean constantTimeEquals(byte[] left, byte[] right) {
        if (left.length != right.length) {
            return false;
        }
        int diff = 0;
        for (int i = 0; i < left.length; i++) {
            diff |= left[i] ^ right[i];
        }
        return diff == 0;
    }
}
