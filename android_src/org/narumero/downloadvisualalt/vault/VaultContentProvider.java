package org.narumero.downloadvisualalt.vault;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.Build;
import android.os.CancellationSignal;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.ParcelFileDescriptor;
import android.os.ProxyFileDescriptorCallback;
import android.os.SystemClock;
import android.os.storage.StorageManager;
import android.provider.OpenableColumns;
import android.system.ErrnoException;
import android.system.OsConstants;
import android.util.Log;

import java.io.File;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.security.GeneralSecurityException;
import java.security.SecureRandom;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

public class VaultContentProvider extends ContentProvider {
    private static final String AUTHORITY = "org.narumero.downloadvisualalt.vault";
    private static final String TAG = "VaultProviderBench";
    private static final long DEFAULT_TTL_MS = 30L * 60L * 1000L;
    private static final SecureRandom RANDOM = new SecureRandom();
    private static final ConcurrentHashMap<String, VaultEntry> ENTRIES = new ConcurrentHashMap<>();
    private static HandlerThread handlerThread;
    private static Handler handler;
    private static volatile String lastBenchmark = "";

    public static String register(String path, String secret, String mime, String displayName, long ttlMillis)
            throws IOException, GeneralSecurityException {
        long startedNs = SystemClock.elapsedRealtimeNanos();
        cleanupExpired();
        VaultEntry entry = new VaultEntry(path, secret, mime, displayName, ttlMillis <= 0 ? DEFAULT_TTL_MS : ttlMillis);
        String token = UUID.randomUUID().toString().replace("-", "") + Long.toHexString(RANDOM.nextLong());
        ENTRIES.put(token, entry);
        recordBenchmark(
                "event=register"
                        + " token=" + shortToken(token)
                        + " size=" + entry.reader.plaintextSize
                        + " reader_open_ms=" + entry.readerOpenMs
                        + " register_ms=" + elapsedMs(startedNs)
                        + " chunk_size=" + entry.reader.chunkSize());
        return new Uri.Builder()
                .scheme("content")
                .authority(AUTHORITY)
                .appendPath("vault")
                .appendPath(token)
                .appendPath(displayName == null || displayName.length() == 0 ? "video.mp4" : displayName)
                .build()
                .toString();
    }

    public static String getLastBenchmark() {
        return lastBenchmark == null ? "" : lastBenchmark;
    }

    public static void revoke(String uriValue) {
        if (uriValue == null) {
            return;
        }
        Uri uri = Uri.parse(uriValue);
        List<String> segments = uri.getPathSegments();
        if (segments.size() >= 2 && "vault".equals(segments.get(0))) {
            retire(ENTRIES.remove(segments.get(1)));
        }
    }

    /** Lock path: no new opens; readers still held by a player close on release. */
    public static void revokeAll() {
        for (String token : ENTRIES.keySet()) {
            retire(ENTRIES.remove(token));
        }
    }

    /** Number of proxy descriptors a player currently holds open. */
    public static int activeStreams() {
        int open = 0;
        for (VaultEntry entry : ENTRIES.values()) {
            open += entry.openCount;
        }
        return open;
    }

    /** Wall-clock ms of the most recent open/read on any entry, 0 if none. */
    public static long lastActivityMs() {
        long last = 0L;
        for (VaultEntry entry : ENTRIES.values()) {
            last = Math.max(last, entry.lastAccessMs);
        }
        return last;
    }

    private static void retire(VaultEntry entry) {
        if (entry == null) {
            return;
        }
        synchronized (entry) {
            entry.revoked = true;
            if (entry.openCount == 0) {
                entry.close();
            }
        }
    }

    @Override
    public boolean onCreate() {
        ensureHandler();
        return true;
    }

    @Override
    public String getType(Uri uri) {
        VaultEntry entry = getEntry(uri);
        return entry == null ? "application/octet-stream" : entry.mime;
    }

    @Override
    public Cursor query(Uri uri, String[] projection, String selection, String[] selectionArgs, String sortOrder) {
        VaultEntry entry = getEntry(uri);
        if (entry == null) {
            return null;
        }
        String[] columns = projection == null ? new String[] {OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE} : projection;
        MatrixCursor cursor = new MatrixCursor(columns, 1);
        MatrixCursor.RowBuilder row = cursor.newRow();
        for (String column : columns) {
            if (OpenableColumns.DISPLAY_NAME.equals(column)) {
                row.add(entry.displayName);
            } else if (OpenableColumns.SIZE.equals(column)) {
                row.add(entry.reader.plaintextSize);
            } else {
                row.add(null);
            }
        }
        return cursor;
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        return openFile(uri, mode, null);
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode, CancellationSignal signal) throws FileNotFoundException {
        long startedNs = SystemClock.elapsedRealtimeNanos();
        if (Build.VERSION.SDK_INT < 26) {
            throw new FileNotFoundException("Proxy file descriptors require Android O or newer.");
        }
        if (mode != null && mode.contains("w")) {
            throw new FileNotFoundException("Vault provider is read-only.");
        }
        VaultEntry entry = getEntry(uri);
        if (entry == null) {
            throw new FileNotFoundException("Vault stream token is unavailable.");
        }
        try {
            StorageManager storage = (StorageManager) getContext().getSystemService(Context.STORAGE_SERVICE);
            ParcelFileDescriptor descriptor = storage.openProxyFileDescriptor(
                    ParcelFileDescriptor.MODE_READ_ONLY,
                    new VaultProxyCallback(entry),
                    ensureHandler());
            synchronized (entry) {
                entry.openCount += 1;
            }
            entry.openedAtNs = SystemClock.elapsedRealtimeNanos();
            recordBenchmark(
                    "event=openFile"
                            + " token=" + shortToken(tokenFromUri(uri))
                            + " open_ms=" + elapsedMs(startedNs)
                            + " since_register_ms=" + msBetween(entry.registeredAtNs, entry.openedAtNs)
                            + " size=" + entry.reader.plaintextSize);
            return descriptor;
        } catch (IOException e) {
            FileNotFoundException wrapped = new FileNotFoundException(e.getMessage());
            wrapped.initCause(e);
            throw wrapped;
        }
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) {
        return null;
    }

    @Override
    public int delete(Uri uri, String selection, String[] selectionArgs) {
        VaultEntry entry = getEntry(uri);
        if (entry == null) {
            return 0;
        }
        revoke(uri.toString());
        return 1;
    }

    @Override
    public int update(Uri uri, ContentValues values, String selection, String[] selectionArgs) {
        return 0;
    }

    private static synchronized Handler ensureHandler() {
        if (handlerThread == null) {
            handlerThread = new HandlerThread("VaultProxyProvider");
            handlerThread.start();
            handler = new Handler(handlerThread.getLooper());
        }
        return handler;
    }

    private static VaultEntry getEntry(Uri uri) {
        cleanupExpired();
        if (!AUTHORITY.equals(uri.getAuthority())) {
            return null;
        }
        List<String> segments = uri.getPathSegments();
        if (segments.size() < 2 || !"vault".equals(segments.get(0))) {
            return null;
        }
        VaultEntry entry = ENTRIES.get(segments.get(1));
        if (entry != null) {
            entry.lastAccessMs = System.currentTimeMillis();
        }
        return entry;
    }

    private static String tokenFromUri(Uri uri) {
        List<String> segments = uri.getPathSegments();
        if (segments.size() >= 2 && "vault".equals(segments.get(0))) {
            return segments.get(1);
        }
        return "";
    }

    private static void cleanupExpired() {
        long now = System.currentTimeMillis();
        for (Map.Entry<String, VaultEntry> item : ENTRIES.entrySet()) {
            VaultEntry entry = item.getValue();
            // Never expire an entry a player still holds open: closing its
            // reader mid-playback is what made external videos die with EIO.
            if (entry.openCount == 0 && now - entry.lastAccessMs > entry.ttlMs) {
                retire(ENTRIES.remove(item.getKey()));
            }
        }
    }

    private static final class VaultEntry {
        final VaultChunkedReader reader;
        final String mime;
        final String displayName;
        final long ttlMs;
        volatile long lastAccessMs;
        final long registeredAtNs;
        final long readerOpenMs;
        volatile long openedAtNs;
        volatile int openCount;
        boolean revoked;
        int readCalls;
        long bytesRead;
        boolean firstReadLogged;

        VaultEntry(String path, String secret, String mime, String displayName, long ttlMs)
                throws IOException, GeneralSecurityException {
            long startedNs = SystemClock.elapsedRealtimeNanos();
            this.reader = new VaultChunkedReader(path, secret);
            this.readerOpenMs = elapsedMs(startedNs);
            this.mime = mime == null || mime.length() == 0 ? "video/mp4" : mime;
            this.displayName = displayName == null || displayName.length() == 0 ? new File(path).getName() : displayName;
            this.ttlMs = ttlMs;
            this.lastAccessMs = System.currentTimeMillis();
            this.registeredAtNs = startedNs;
        }

        void close() {
            reader.close();
        }
    }

    private static final class VaultProxyCallback extends ProxyFileDescriptorCallback {
        private final VaultEntry entry;

        VaultProxyCallback(VaultEntry entry) {
            this.entry = entry;
        }

        @Override
        public long onGetSize() {
            return entry.reader.plaintextSize;
        }

        @Override
        public int onRead(long offset, int size, byte[] data) throws ErrnoException {
            long startedNs = SystemClock.elapsedRealtimeNanos();
            try {
                int read = entry.reader.read(offset, size, data);
                long readMs = elapsedMs(startedNs);
                entry.lastAccessMs = System.currentTimeMillis();
                synchronized (entry) {
                    entry.readCalls += 1;
                    entry.bytesRead += Math.max(0, read);
                    if (!entry.firstReadLogged && read > 0) {
                        entry.firstReadLogged = true;
                        long nowNs = SystemClock.elapsedRealtimeNanos();
                        recordBenchmark(
                                "event=first_read"
                                        + " since_register_ms=" + msBetween(entry.registeredAtNs, nowNs)
                                        + " since_open_ms=" + msBetween(entry.openedAtNs, nowNs)
                                        + " read_ms=" + readMs
                                        + " offset=" + offset
                                        + " requested=" + size
                                        + " bytes=" + read);
                    }
                }
                return read;
            } catch (IOException | GeneralSecurityException e) {
                throw new ErrnoException("vault read failed", OsConstants.EIO);
            }
        }

        @Override
        public void onRelease() {
            synchronized (entry) {
                entry.openCount = Math.max(0, entry.openCount - 1);
                entry.lastAccessMs = System.currentTimeMillis();
                if (entry.revoked && entry.openCount == 0) {
                    entry.close();
                }
                recordBenchmark(
                        "event=release"
                                + " read_calls=" + entry.readCalls
                                + " bytes=" + entry.bytesRead);
            }
        }
    }

    private static long elapsedMs(long startedNs) {
        return Math.max(0L, (SystemClock.elapsedRealtimeNanos() - startedNs) / 1000000L);
    }

    private static long msBetween(long startNs, long endNs) {
        if (startNs <= 0L || endNs <= 0L || endNs < startNs) {
            return 0L;
        }
        return (endNs - startNs) / 1000000L;
    }

    private static String shortToken(String token) {
        if (token == null || token.length() <= 8) {
            return token == null ? "" : token;
        }
        return token.substring(0, 8);
    }

    private static void recordBenchmark(String message) {
        lastBenchmark = message;
        Log.i(TAG, message);
    }

}
