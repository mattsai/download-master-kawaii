# Vault Notes

## Brutal summary

The vault idea is good, but the current implementation was trying to behave like a full private gallery while rebuilding too much UI and reading too much media into memory. That is why it feels inefficient: every refresh can reconstruct the popup, reset layout, restart thumbnail work, and make scroll position fragile. The biggest immediate risk is not encryption; it is operational UX failure with many files.

## Problems found

- Scroll preservation was too weak. The app only stored `scroll_y`, so when content height changed after import, thumbnail creation, or gallery rebuild, the same fraction could land somewhere else, often near the top.
- Batch import completion rebuilt the vault and then registered another rebuild on popup dismiss. That is pointless churn and makes the "back to top" behavior easier to reproduce.
- The gallery rendered every vault item synchronously. With many files, that blocks the UI and makes a manual "mostrar mas" style flow tempting, but that button is the wrong fix for a vault gallery.
- Duplicate imports were processed too late. The app read the whole Android URI payload before detecting many duplicates, even when Android metadata already had enough information to skip the read.
- File reads still end as full in-memory payloads because the encryption API currently takes full bytes. Chunked input reduces read pressure, but true large-file streaming would require changing the crypto/storage format.
- Thumbnail generation is still a performance hot spot. It is queued in a worker, but the gallery still creates many card widgets and thumbnail targets.
- The UI in `current_vault_state.png` shows the older vault as cramped: long titles cover thumbnails, cards waste vertical space, and the action buttons dominate the preview.
- Private preview is intentionally constrained now. If Kivy cannot play a format internally, the app should not fall back to an external viewer because that can publish private media.

## Local crawl / artifact findings

- No repo-local file with `crawl` in the name was found.
- `device_patch/` contains old extracted or patched Android artifacts: `android_app.pyc`, `current_android_app.pyc`, ffmpeg pyc/source artifacts, and sample vault media.
- `device_patch/vault_sample_encrypted.dvlt` and `device_patch/vault_sample_decrypted.png` prove the local vault crypto/debug loop existed before the current private APK.
- `current_vault_state.png` is useful evidence of the old vault UX: visible scroll bar, multiple cards, export/delete actions, and crowded titles over previews.
- May 20 screenshots (`vault_check*.png`, `vault_pwd_*`, `vault_timeout_check.png`) show the recent validation pass focused on vault open/password/timeout behavior, not large-gallery scalability.
- ADB disconnected during this review, so current on-device vault index/counts could not be pulled with `run-as`.

## Changes made in this pass

- Replaced fragile `scroll_y`-only restore with folder-scoped pixel offset restore.
- Restores scroll several times after opening the vault, so Kivy layout growth does not immediately override the saved position.
- Removed the extra batch-import refresh-on-dismiss that rebuilt the vault a second time.
- Populates vault cards in small automatic batches instead of blocking the UI or requiring a manual "mostrar mas" button.
- Added Android URI metadata preflight so duplicate imports can skip full payload reads when name and size already match a stored vault item.
- Changed descriptor reads to chunked reads before handing bytes to encryption.

## May 20 follow-up

- Import progress now shows an explicit `current/total - percent%` line instead of only "1 of X".
- Added `Borrar duplicados` inside the loaded vault. It scans the current folder scope, keeps the first matching original-name plus size pair, and deletes later duplicate vault entries.
- Added `Exportar todo` inside the loaded vault. It exports all files in the current folder scope back to public storage and removes exported entries from the vault.
- Bulk delete/export uses the same progress popup, so large cleanup jobs are no longer blind 1x1 work.
- Vault action buttons were moved toward cream/white text instead of dark navy text on light buttons.

## May 20 performance follow-up

- Added partial video decrypt for thumbnail generation. Video thumbnails now try to decrypt only the first 8 MB of the vault file before falling back to full decrypt if Android cannot extract a frame from the partial file.
- Full open/export still uses verified full decrypt. The partial path is intentionally only for non-authoritative thumbnails because the full HMAC cannot be verified without reading the complete ciphertext.
- Added `Limpiar basura` to delete physical vault files in `.vault/items` that are not referenced by `index.json`.
- Confirmed PBKDF2 key derivation was already cached by `@lru_cache(maxsize=4)`; the cache is now cleared when the vault locks.

## May 20 import/background follow-up

- Current import is still an in-app worker thread, not an Android foreground service. The app must stay open; do not lock the phone or swipe the app away during a batch.
- The import progress popup now requests `FLAG_KEEP_SCREEN_ON`, so the screen should not sleep while import/export/cleanup is running.
- Selected-file import uses Android `openFileDescriptor` plus chunked vault encryption, so it does not need to read the whole video into RAM first.
- Folder import was still on the older full-payload path. It has been moved to the same streaming store path as selected-file import.
- A real background/prepare queue would need a persisted job manifest plus resume semantics, and a true Android foreground service if it must continue after the app is backgrounded or the screen is locked.

## May 21 vault UX follow-up

- The main vault actions were too noisy on mobile after adding bulk cleanup/export controls.
- The vault action area is now a compact 3-column grid with short labels: files, folder, duplicates, export, junk, new, close, plus back when inside a subfolder.
- `Limpiar basura` / junk cleanup means orphan cleanup: delete physical `.dvlt` files under `.vault/items` that are not referenced by `index.json`. It should not delete visible vault items.
- Tapping a video previously opened a private preview that could look empty if Kivy's video widget did not render, leaving only `Exportar` and `Cerrar`.
- Video preview now opens with a thumbnail/internal preview area plus explicit `Reproducir`, `Pausa`, `Exportar`, and `Cerrar` controls.

## May 21 performance follow-up

- Brutal issue found: open/export still had a full in-memory path (`read_bytes` -> decrypt all -> `write_bytes`) for vault files.
- Opening a vault item now materializes the private preview in a worker thread and streams decrypt output to disk instead of building the whole payload in RAM.
- Exporting one vault item now runs in a worker thread too. `Exportar todo` already used a worker, but the single-file export path was inconsistent and could freeze on large videos.
- Video thumbnail generation no longer falls back to full video decrypt when the 8 MB partial decrypt cannot produce a frame. That means some weird videos may show no thumbnail, but the gallery should not burn hundreds of MB just for one frame.
- The old unused `_read_vault_item_bytes` helper was removed so future changes do not accidentally reintroduce the full-RAM vault path.
- Open/export progress now reports the integrity-check pass separately as `Verificando archivo privado`. Previously it could sit on `Preparando preview privado` at 0% while the HMAC pass read the file.

## May 21 video playback correction

- Kivy's internal `Video` widget accepted the play button on the Pixel but did not visibly render/play the materialized vault video.
- Removed the misleading primary `Reproducir`/`Pausa` controls from video preview.
- Added explicit `Abrir preview temporal` for videos. It publishes a temporary preview item and sends it to Android's normal video apps, then the app cleanup path removes pending preview URIs when returning.
- This is intentionally explicit rather than automatic because it crosses the app-private vault boundary. `Exportar` remains the durable public copy path.

## May 21 vault format v1 performance pass

- Implemented the no-format-migration performance fix: v1 decrypt now reads the `.dvlt` once, updates HMAC, decrypts, and writes the temp output in the same pass.
- Integrity is still enforced before the temp file becomes the final preview path. If HMAC fails at the end, the caller deletes the `.tmp` file and the preview is not used.
- Added persistent private thumbnails under `.vault/thumbs`. These are app-private, not public gallery files.
- Added `.nomedia` markers under `.vault`, `.vault/items`, `.vault/preview`, and `.vault/thumbs`.
- Gallery thumbnail generation now writes into `.vault/thumbs` instead of volatile `.vault/preview`, so opening the vault can reuse previews across sessions.

## May 21 video direct external preview pass

- Video tap no longer starts with `Abriendo archivo privado`. It opens the video action popup immediately using the cached thumbnail/placeholder.
- `Abrir preview temporal` now streams decrypt output directly into the temporary Android MediaStore preview item.
- This removes the previous extra path: `.dvlt` -> private preview file -> public temporary preview copy.
- The remaining heavy step is now only the explicit external-preview creation after the user taps that button.

## May 21 progressive external preview pass

- `Abrir preview temporal` now launches the external viewer after an initial buffer is written instead of waiting for the entire temporary preview to finish.
- The decrypt/write worker continues filling the same temporary MediaStore item in the background.
- This is best-effort progressive playback. External Android players may still wait if the MP4 layout or player does not support reading a growing file.
- The writer flushes before launching the external viewer, so the Android player has real buffered bytes available when it starts.
- The progress popup title now uses the same cream text as the progress body instead of the hard-to-read dark title color.

## May 21 external preview reliability correction

- The progressive MediaStore preview was too optimistic. Some Android video players open the partial file but then stay on loading, especially for large MP4/MOV files or when the user seeks before the write finishes.
- `Preparar y abrir video` now waits until the temporary player file is fully written before launching the external viewer.
- This is slower for huge vault videos, but it avoids opening a broken or half-readable player session.
- The user-facing hint no longer says the phone preview is unreliable; it explains the actual flow: create a temporary player file, then open it.

## May 21 vault cancellation pass

- The long-running vault progress popup now has a `Cancelar` button.
- Cancel is cooperative: import/export/open/video-prepare/delete-duplicates/clean-orphans check cancellation between chunks or items, stop work, close the popup, and return to the vault.
- Partial private preview `.tmp` files and partial vault import files are removed when cancellation happens.
- Temporary external preview MediaStore items are deleted if video preparation is canceled before launch.

## May 21 vault v2 streaming pass

- Added `DVLT2`, a chunked vault format. Each chunk has its own integrity tag, so a reader can verify and decrypt only the byte range requested by a video player.
- New vault imports now write `.dvlt2` files using chunked encryption.
- Existing v1 items remain readable/exportable.
- Added a `V2` vault action to migrate old v1 files in the current folder scope to `.dvlt2` without writing a plaintext full-size file.
- Videos stored as v2 now use a private local `127.0.0.1` range-streaming server for the video open action, so Android players can request the original video by byte ranges instead of waiting for the whole file to be materialized.
- Legacy v1 videos still fall back to the slower temporary-file path until migrated.

## May 21 vault v2 streaming hardening

- Stream tokens now cache the v2 reader, header, derived keys, plaintext size, and recent decrypted chunks instead of recalculating all of that for every HTTP range request.
- The local streaming server keeps tokens alive with a TTL instead of deleting them immediately when Android returns from the external player.
- The server now sends `Cache-Control: no-store` and serves ranges through the cached reader.
- The v2 reader has an LRU plaintext chunk cache so repeated seeks and small player reads do not repeatedly verify/decrypt the same chunk.
- The v2 reader now keeps the vault file open per stream token and closes it when the token expires or the vault locks.
- Stream tokens log basic diagnostics when pruned: requests, range count, bytes served, disconnects, read errors, cache hits/misses, and last range.
- Migration writes a small `migration.json` state file while converting and cleans stale `.dvlt2.tmp` files on app start.
- Vault gallery item metadata now shows `V1` or `V2`; v1 video popups explain that migration is needed for faster original playback.
- HTTP byte-range parsing was moved into a small tested helper, covering full, open-ended, closed, suffix, clamped, and invalid range requests.
- The vault now exposes a `Stats stream` action for the most recent/current stream diagnostics.
- The `V2` action is hidden when the current folder scope has no legacy v1 items.
- If local stream launch fails after creating a token, the token reader is closed and the app falls back to temporary-file preparation with a clear status.
- Startup migration recovery can now promote a completed `.dvlt2` target into `index.json` if the app died after writing the target but before clearing migration state.

## May 21 vault v2 pre-install failure-prep pass

- The v2 video open action now does a local `Range: bytes=0-0` probe before launching Android's player. This proves the private HTTP server, token, v2 header, first chunk HMAC, and range decrypt path are alive before leaving the app.
- If that probe fails, the stream token is closed and the app falls back to the temporary player-file path instead of opening a doomed external player.
- V2 video popups now include a manual slow fallback that bypasses streaming and writes a temporary player file. This is for the case where Android accepts the local URL but the chosen video app still hangs.
- Full-file V2 decrypt for export/fallback now reuses one `VaultV2RangeReader` instead of reopening/re-reading header state for every chunk.

## May 21 vault v2 stream lifecycle correction

- Removed the confusing manual temporary-player button from the visible video controls; it duplicated the primary open action.
- The attempted background prefetch was removed because it can compete with the first video load on phone CPU.
- Closing/dismissing the vault popup now force-prunes active stream tokens only when the app is not in the middle of launching an external player. This avoids killing the stream just as Google Photos starts reading it.

## May 21 vault video action simplification

- Removed the always-visible manual fallback video button because it duplicated the primary open action and confused the flow.
- The video popup now exposes one primary action, `Abrir video`. For v2 it tries private streaming first; if that cannot even start, it automatically falls back to preparing a temporary player file.

## May 21 vault main-menu cleanup

- The vault main action row is no longer a wall of maintenance buttons.
- Main vault buttons now focus on normal navigation/actions: back when needed, import files, import folder, new folder, tools, close.
- Maintenance actions moved behind `Herramientas`: export all, delete duplicates, clean junk/orphans, migrate v2 when needed, and stream stats.

## May 21 DVLT3 playback optimization

- Added `DVLT3`, a faster chunked vault format for heavy video playback.
- New imports now write `.dvlt3` with 256 KB chunks instead of `.dvlt2` with 1 MB chunks.
- DVLT3 keeps per-chunk HMAC verification, but uses a per-chunk SHAKE keystream instead of the old 32-byte HMAC keystream loop. This should reduce CPU cost for open/seek on large videos.
- Streaming now supports both DVLT2 and DVLT3 readers. Cards show `V3` for optimized files.
- `Herramientas` now exposes playback optimization for old V1/V2 files; it rewrites them to DVLT3 without creating a plaintext public file.

## Recommended direction

Keep the private vault internal. Do not add external viewers. Stop rebuilding the whole popup for every small state change. Next real upgrade should be a virtualized/recycled gallery or a dedicated vault screen instead of a popup if the file count keeps growing.

Final verdict: **Promising but poorly executed**

Single most important next action: validate with 100+ vault items on the phone and confirm scroll stays where the user left it after import, duplicate import, preview, and export.
