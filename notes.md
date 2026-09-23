# Contract Notes

## Active product split

This repo is being handled as two parallel variants:

1. Public version
2. Internal version

## Public version contract

- This is the general release intended for sharing and GitHub-facing work.
- Do not include vault, hidden gallery, PIN lock, encrypted storage, or stealth-entry flows here.
- Keep the UI simple and public-safe.
- Visible download choices should stay limited to the public-facing options only.
- `Video <= 720p` is currently an internal fallback path, not a visible UI option.
- Visible public video options are `Mejor calidad :3`, `480p ligero`, and `360p`.
- MP3 remains separate from the public video select list.
- The helper text for the best-quality option is `Busca la mejor resolucion :3`.
- Download flow should try the highest quality first and automatically step down on failure.
- Audio paths should also degrade gracefully on failure instead of hard-failing when a safer fallback exists.

## Internal version contract

- This is the private variant for Alvaro only.
- The internal version may include the vault / hidden gallery concept and related private media features.
- Internal-only privacy features must not be merged into the public release by accident.
- If vault work resumes, keep it isolated from the public variant changes.
- Internal vault trigger: typing `314159265 :` in the link field opens the hidden vault popup.
- Hidden vault mode stores future downloads encrypted under the app-private vault directory and skips MediaStore / gallery publishing.

## Agent rules

- Before implementing new work, decide explicitly whether the request belongs to the public version or the internal version.
- If the request is ambiguous, default to preserving the public version as clean and vault-free.
- Do not reintroduce vault code into the public APK.
- Do not expose internal-only controls in the public UI.
- Keep fallback download behavior available even if lower-quality rescue modes are hidden from the UI.

## Current public state

- Public UI uses a video select list with `Mejor calidad :3`, `480p ligero`, and `360p`.
- Public UI hides direct `720p` selection.
- MP3 is not inside the video select list.
- Public downloads still use automatic fallback logic behind the scenes.
- The public APK can search for best quality first, then fall back through safer formats if needed.
