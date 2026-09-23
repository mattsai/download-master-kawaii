package org.narumero.downloadvisualalt.vault;

final class Shake256 {
    private static final int RATE_BYTES = 136;
    private static final long[] ROUND_CONSTANTS = new long[] {
        0x0000000000000001L, 0x0000000000008082L, 0x800000000000808aL,
        0x8000000080008000L, 0x000000000000808bL, 0x0000000080000001L,
        0x8000000080008081L, 0x8000000000008009L, 0x000000000000008aL,
        0x0000000000000088L, 0x0000000080008009L, 0x000000008000000aL,
        0x000000008000808bL, 0x800000000000008bL, 0x8000000000008089L,
        0x8000000000008003L, 0x8000000000008002L, 0x8000000000000080L,
        0x000000000000800aL, 0x800000008000000aL, 0x8000000080008081L,
        0x8000000000008080L, 0x0000000080000001L, 0x8000000080008008L
    };
    private static final int[] RHO = new int[] {
        0, 1, 62, 28, 27,
        36, 44, 6, 55, 20,
        3, 10, 43, 25, 39,
        41, 45, 15, 21, 8,
        18, 2, 61, 56, 14
    };
    private static final int[] PI = new int[] {
        0, 10, 20, 5, 15,
        16, 1, 11, 21, 6,
        7, 17, 2, 12, 22,
        23, 8, 18, 3, 13,
        14, 24, 9, 19, 4
    };

    private Shake256() {
    }

    static byte[] digest(byte[] input, int outputLength) {
        long[] state = new long[25];
        int offset = 0;
        while (input.length - offset >= RATE_BYTES) {
            xorBlock(state, input, offset, RATE_BYTES);
            keccakF(state);
            offset += RATE_BYTES;
        }

        byte[] block = new byte[RATE_BYTES];
        int remaining = input.length - offset;
        System.arraycopy(input, offset, block, 0, remaining);
        block[remaining] ^= 0x1f;
        block[RATE_BYTES - 1] ^= (byte) 0x80;
        xorBlock(state, block, 0, RATE_BYTES);
        keccakF(state);

        byte[] output = new byte[outputLength];
        int written = 0;
        while (written < outputLength) {
            int take = Math.min(RATE_BYTES, outputLength - written);
            extractBlock(state, output, written, take);
            written += take;
            if (written < outputLength) {
                keccakF(state);
            }
        }
        return output;
    }

    private static void xorBlock(long[] state, byte[] block, int offset, int length) {
        for (int i = 0; i < length; i++) {
            int lane = i >>> 3;
            int shift = (i & 7) << 3;
            state[lane] ^= ((long) block[offset + i] & 0xffL) << shift;
        }
    }

    private static void extractBlock(long[] state, byte[] output, int offset, int length) {
        for (int i = 0; i < length; i++) {
            int lane = i >>> 3;
            int shift = (i & 7) << 3;
            output[offset + i] = (byte) ((state[lane] >>> shift) & 0xffL);
        }
    }

    private static void keccakF(long[] a) {
        long[] b = new long[25];
        long[] c = new long[5];
        long[] d = new long[5];
        for (long rc : ROUND_CONSTANTS) {
            for (int x = 0; x < 5; x++) {
                c[x] = a[x] ^ a[x + 5] ^ a[x + 10] ^ a[x + 15] ^ a[x + 20];
            }
            for (int x = 0; x < 5; x++) {
                d[x] = c[(x + 4) % 5] ^ Long.rotateLeft(c[(x + 1) % 5], 1);
            }
            for (int x = 0; x < 5; x++) {
                for (int y = 0; y < 5; y++) {
                    a[x + 5 * y] ^= d[x];
                }
            }

            for (int i = 0; i < 25; i++) {
                b[PI[i]] = Long.rotateLeft(a[i], RHO[i]);
            }

            for (int y = 0; y < 5; y++) {
                int row = 5 * y;
                for (int x = 0; x < 5; x++) {
                    a[row + x] = b[row + x] ^ ((~b[row + ((x + 1) % 5)]) & b[row + ((x + 2) % 5)]);
                }
            }
            a[0] ^= rc;
        }
    }
}
