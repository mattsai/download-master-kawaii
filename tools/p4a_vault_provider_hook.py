from __future__ import annotations

from pathlib import Path


PROVIDER_XML = """
        <provider
            android:name="org.narumero.downloadvisualalt.vault.VaultContentProvider"
            android:authorities="org.narumero.downloadvisualalt.vault"
            android:exported="false"
            android:grantUriPermissions="true" />
"""


def _patch_manifest(manifest_path: Path) -> bool:
    if not manifest_path.exists():
        return False

    manifest = manifest_path.read_text(encoding="utf-8")
    if "org.narumero.downloadvisualalt.vault.VaultContentProvider" in manifest:
        return True
    marker = "    </application>"
    if marker not in manifest:
        raise ValueError(f"Could not find application close tag in {manifest_path}.")
    manifest = manifest.replace(marker, PROVIDER_XML + marker, 1)
    manifest_path.write_text(manifest, encoding="utf-8")
    return True


def _patch_generated_manifests() -> None:
    patched = False
    for manifest_path in (Path("src/main/AndroidManifest.xml"), Path("AndroidManifest.xml")):
        patched = _patch_manifest(manifest_path) or patched
    if not patched:
        raise FileNotFoundError("AndroidManifest.xml was not generated before provider hook.")


def after_apk_build(_toolchain) -> None:
    _patch_generated_manifests()


def before_apk_assemble(_toolchain) -> None:
    _patch_generated_manifests()
