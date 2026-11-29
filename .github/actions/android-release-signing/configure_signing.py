#!/usr/bin/env python3
"""Restore a release keystore and wire it into a Flutter Android project.

Configured through the environment by the composite action
(``.github/actions/android-release-signing``):

    PROJECT_DIR       Flutter project root, relative to GITHUB_WORKSPACE
    KEYSTORE_BASE64   base64-encoded PKCS#12 / JKS keystore
    STORE_PASSWORD    keystore password
    KEY_PASSWORD      key password
    KEY_ALIAS         key alias

The script:

1. decodes the keystore into ``android/app/release.jks``;
2. writes ``android/key.properties`` with an absolute ``storeFile``;
3. when the Android module does not already read ``key.properties``,
   injects a release signing config into ``build.gradle.kts`` or
   ``build.gradle`` and points the release build type at it.

It is idempotent and never prints secrets.
"""

from __future__ import annotations

import base64
import binascii
import os
import re
import sys
from pathlib import Path

MARKER = "android-release-signing (managed by .github/actions/android-release-signing)"

KOTLIN_IMPORT = "import java.util.Properties"

KOTLIN_LOAD = """// __MARKER__
val keystoreProperties = Properties()
val keystorePropertiesFile = rootProject.file("key.properties")
if (keystorePropertiesFile.exists()) {
    keystoreProperties.load(keystorePropertiesFile.inputStream())
}

"""

KOTLIN_SIGNING = """    // __MARKER__
    signingConfigs {
        create("release") {
            storeFile = keystoreProperties["storeFile"]?.let { file(it) }
            storePassword = keystoreProperties["storePassword"] as String?
            keyAlias = keystoreProperties["keyAlias"] as String?
            keyPassword = keystoreProperties["keyPassword"] as String?
        }
    }
"""

KOTLIN_BUILD_TYPES = """    buildTypes {
        release {
            signingConfig = signingConfigs.getByName("release")
        }
    }
"""

GROOVY_LOAD = """// __MARKER__
def keystoreProperties = new Properties()
def keystorePropertiesFile = rootProject.file('key.properties')
if (keystorePropertiesFile.exists()) {
    keystorePropertiesFile.withInputStream { keystoreProperties.load(it) }
}

"""

GROOVY_SIGNING = """    // __MARKER__
    signingConfigs {
        release {
            storeFile keystoreProperties['storeFile'] ? file(keystoreProperties['storeFile']) : null
            storePassword keystoreProperties['storePassword']
            keyAlias keystoreProperties['keyAlias']
            keyPassword keystoreProperties['keyPassword']
        }
    }
"""

GROOVY_BUILD_TYPES = """    buildTypes {
        release {
            signingConfig signingConfigs.release
        }
    }
"""

ANDROID_RE = r"(?m)^android[ \t]*\{"
BUILD_TYPES_RE = r"(?m)^[ \t]*buildTypes[ \t]*\{"
RELEASE_RE = r"(?m)^[ \t]*release[ \t]*\{"


class PatchError(RuntimeError):
    """Raised when the Gradle script cannot be patched safely."""


def fail(message: str) -> None:
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(1)


def log(message: str) -> None:
    print(f"  {message}")


def template(body: str) -> str:
    return body.replace("__MARKER__", MARKER)


def prop_value(value: str) -> str:
    """Escape a value for java.util.Properties syntax."""
    return value.replace("\\", "\\\\")


def require_env(name: str) -> str:
    value = (os.environ.get(name) or "").strip()
    if not value:
        fail(f"{name} is empty; configure the Android signing secrets.")
    return value


def decode_keystore() -> bytes:
    raw = (os.environ.get("KEYSTORE_BASE64") or "").strip()
    if not raw:
        fail("KEYSTORE_BASE64 is empty; configure the Android signing secrets.")
    compact = re.sub(r"\s+", "", raw)
    try:
        data = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError):
        fail("KEYSTORE_BASE64 is not valid base64.")
    if not data:
        fail("KEYSTORE_BASE64 decodes to an empty file.")
    return data


def resolve_project_dir() -> Path:
    value = (os.environ.get("PROJECT_DIR") or "src/app").strip()
    base = Path(os.environ.get("GITHUB_WORKSPACE") or os.getcwd())
    path = Path(value)
    if not path.is_absolute():
        path = base / path
    return path.resolve()


def find_block(
    text: str, pattern: str, start: int = 0, end: int | None = None
) -> tuple[int, int, int] | None:
    """Find `<pattern> { ... }` and return (match_start, open_brace, close_brace)."""
    end = len(text) if end is None else end
    match = re.search(pattern, text[start:end])
    if match is None:
        return None
    match_start = start + match.start()
    open_brace = start + match.end() - 1
    if open_brace >= end or text[open_brace] != "{":
        return None
    depth = 0
    for index in range(open_brace, end):
        char = text[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return match_start, open_brace, index
    return None


def has_custom_release_signing(text: str, kotlin: bool) -> bool:
    """True when the script already declares a release signing config."""
    if kotlin:
        return bool(re.search(r'create\s*\(\s*["\']release["\']', text))
    return bool(
        re.search(r"(?s)signingConfigs\s*\{.*?\brelease\s*\{[^}]*storeFile", text)
    )


def inject_release_signing(text: str, kotlin: bool) -> str:
    """Add a release signing config and point buildTypes.release at it."""
    android = find_block(text, ANDROID_RE)
    if android is None:
        raise PatchError("no top-level `android {` block found")

    load = template(KOTLIN_LOAD if kotlin else GROOVY_LOAD)
    text = text[: android[0]] + load + text[android[0]:]

    android = find_block(text, ANDROID_RE)
    assert android is not None  # the block existed a moment ago
    open_brace, close_brace = android[1], android[2]

    signing = template(KOTLIN_SIGNING if kotlin else GROOVY_SIGNING)
    build_types = find_block(text, BUILD_TYPES_RE, open_brace, close_brace)
    release = None
    if build_types is not None:
        release = find_block(text, RELEASE_RE, build_types[0], build_types[2])

    if release is not None:
        start, stop = release[0], release[2] + 1
        block = text[start:stop]
        if kotlin:
            block = block.replace(
                'signingConfigs.getByName("debug")',
                'signingConfigs.getByName("release")',
            ).replace(
                "signingConfigs.getByName('debug')",
                "signingConfigs.getByName('release')",
            )
        else:
            block = block.replace("signingConfigs.debug", "signingConfigs.release")
        text = text[:start] + block + text[stop:]
        return text[: open_brace + 1] + "\n" + signing + text[open_brace + 1:]

    extra = KOTLIN_BUILD_TYPES if kotlin else GROOVY_BUILD_TYPES
    return (
        text[: open_brace + 1]
        + "\n"
        + signing
        + extra
        + text[open_brace + 1:]
    )


def patch_kotlin(text: str) -> str:
    # Inside a Kotlin DSL script `java` resolves to Project.java, so
    # `java.util.Properties()` does not compile. Import the class instead.
    text = text.replace("java.util.Properties()", "Properties()")
    text = re.sub(
        r"(?m)^[ \t]*import[ \t]+java\.util\.Properties[ \t]*\r?\n", "", text
    )
    return KOTLIN_IMPORT + "\n" + inject_release_signing(text.lstrip("\n"), kotlin=True)


def patch_groovy(text: str) -> str:
    return inject_release_signing(text, kotlin=False)


def find_app_gradle(project: Path) -> Path:
    android = project / "android"
    candidates: list[Path] = []
    for pattern in ("*/build.gradle.kts", "*/build.gradle"):
        candidates.extend(sorted(android.glob(pattern)))

    apps: list[Path] = []
    for path in candidates:
        try:
            body = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if "com.android.application" in body:
            apps.append(path)

    if not apps:
        raise PatchError(
            "no Android application module found (expected a build.gradle[.kts] "
            "under android/ applying com.android.application)"
        )
    if len(apps) > 1:
        names = ", ".join(str(path.relative_to(project)) for path in apps)
        raise PatchError(f"multiple Android application modules found: {names}")
    return apps[0]


def main() -> None:
    project = resolve_project_dir()
    if not (project / "android").is_dir():
        fail(f"{project}/android not found; check the project-path input")

    keystore_bytes = decode_keystore()
    store_password = require_env("STORE_PASSWORD")
    key_password = require_env("KEY_PASSWORD")
    key_alias = require_env("KEY_ALIAS")

    gradle_file = find_app_gradle(project)
    android_dir = project / "android"
    keystore = gradle_file.parent / "release.jks"
    keystore.parent.mkdir(parents=True, exist_ok=True)
    keystore.write_bytes(keystore_bytes)
    keystore.chmod(0o600)
    log(f"Keystore restored to {keystore.relative_to(project)}")

    key_properties = android_dir / "key.properties"
    key_properties.write_text(
        "storeFile={store_file}\n"
        "storePassword={store_password}\n"
        "keyAlias={key_alias}\n"
        "keyPassword={key_password}\n".format(
            store_file=prop_value(str(keystore)),
            store_password=prop_value(store_password),
            key_alias=prop_value(key_alias),
            key_password=prop_value(key_password),
        ),
        encoding="utf-8",
    )
    key_properties.chmod(0o600)
    log(f"Wrote {key_properties.relative_to(project)}")

    text = gradle_file.read_text(encoding="utf-8-sig")
    if MARKER in text:
        log(f"{gradle_file.relative_to(project)} is already configured")
        return
    if "key.properties" in text or "keystoreProperties" in text:
        log(
            f"{gradle_file.relative_to(project)} already reads key.properties; "
            "leaving it untouched"
        )
        return

    kotlin = gradle_file.suffix == ".kts"
    if has_custom_release_signing(text, kotlin):
        raise PatchError(
            f"{gradle_file.relative_to(project)} already defines a release signing "
            "config that does not read key.properties; refusing to overwrite it. "
            "Make the project read android/key.properties or sign outside this action."
        )

    try:
        patched = patch_kotlin(text) if kotlin else patch_groovy(text)
    except PatchError as exc:
        raise PatchError(f"{gradle_file.relative_to(project)}: {exc}") from exc

    if not patched.strip():
        raise PatchError("signing patch produced an empty Gradle script")
    if MARKER not in patched:
        raise PatchError("signing patch did not apply; refusing to continue")

    gradle_file.write_text(patched, encoding="utf-8")
    log(f"Injected release signing into {gradle_file.relative_to(project)}")
    log("Release builds are now signed with the provided keystore.")


if __name__ == "__main__":
    try:
        main()
    except PatchError as exc:
        fail(str(exc))
