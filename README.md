# Flutter APK Builder

Build a release APK from **any Flutter repository** — optionally signed with
your own keystore, started by hand only.

[简体中文](README.zh-CN.md)

A manual, generic Flutter build workflow:

## What it does

1. Checks out the workflow repository (for the signing action).
2. Checks out the Flutter repository you point it at, at the branch, tag or
   commit you choose.
3. When signing is enabled, restores your release keystore and wires it into
   the Android build.
4. Runs `flutter build apk --release` (split per ABI by default).
5. Uploads the APKs as workflow artifacts, and optionally publishes a GitHub
   release.

There is exactly one trigger: `workflow_dispatch`. No `schedule`, no `push`,
no tag watching, no "build the latest upstream release" logic.

## Quick start

1. Copy `.github/workflows/build-flutter-apk.yml`, `.github/actions/android-release-signing/`
   and `LICENSE` into your repository, or use this repository as a template.
2. Optionally add the signing secrets described below and set `sign` to `true`
   when dispatching the workflow.
3. Open **Actions → Build Flutter APK → Run workflow**.
4. Download the APK from the run page (or from the release, if you set a tag).

### Secrets

Only needed when `sign` is enabled (off by default):

- **`ANDROID_KEYSTORE_BASE64`** — base64 of the release keystore (`.jks` / `.p12`)
- **`ANDROID_KEYSTORE_PASSWORD`** — keystore password
- **`ANDROID_KEY_PASSWORD`** — key password (often the same)
- **`ANDROID_KEY_ALIAS`** — key alias

Optional:

- **`SOURCE_TOKEN`** — a token with read access to the target repository. Needed
  when building a **private** repository other than the one running the
  workflow. Without it the workflow falls back to `GITHUB_TOKEN`.

Generate a keystore and encode it:

```bash
keytool -genkeypair -v -keystore release.jks -alias release \
  -keyalg RSA -keysize 2048 -validity 10000
base64 -w0 release.jks > release.jks.b64     # Linux
base64 -i release.jks -o release.jks.b64     # macOS
```

Paste the contents of `release.jks.b64` into `ANDROID_KEYSTORE_BASE64`. Keep the
keystore and its passwords somewhere safe: losing them means you can no longer
ship updates that install over an existing app.

## Inputs

All inputs are optional. Empty strings fall back to the defaults described here.

- **`repository`** — repository to build, as `owner/repo`. Empty builds the
  repository that runs the workflow.
- **`ref`** — branch, tag or commit SHA. Empty builds the target repository's
  default branch; if `repository` is empty, the dispatched commit is built.
- **`project-path`** — Flutter project directory inside the repository, e.g.
  `app`. Empty means the repository root.
- **`flutter-channel`** — `stable` (default) or `beta`.
- **`flutter-version`** — exact Flutter SDK version, e.g. `3.35.2`. Empty uses
  the latest release on the chosen channel.
- **`java-version`** — JDK used for the Android build, default `17`.
- **`build-args`** — extra arguments appended to `flutter build apk --release`,
  default `--split-per-abi`. Remove it for a single `app-release.apk`.
- **`sign`** — sign the build with the keystore secrets, default `false`.
  By default the build keeps the project's own signing configuration (usually
  the debug key); set it to `true` explicitly to sign.
- **`gradle-properties`** — extra Gradle properties (`KEY=VALUE`, one per line)
  appended to `android/gradle.properties`. Useful for CI memory limits.
- **`release-tag`** — create or update a GitHub release with this tag and
  attach the APKs. Empty only uploads workflow artifacts. The release is
  created in the repository **running the workflow**, not in the built
  repository.
- **`free-disk-space`** — reclaim disk space on the runner before building,
  default `true`. Removes preinstalled SDKs this workflow never uses (dotnet,
  GHC, CodeQL, old Android NDKs, Docker images). Disable it on a self-hosted
  runner where that space is needed by something else.
- **`cache-flutter`** — cache the Flutter SDK between runs, default `true`.
  The archive is large; disable it if cache saves fail on a full disk.
- **`cache-pub`** — cache pub packages between runs, default `true`. Small and
  cheap compared with the SDK archive.

## Outputs

- Workflow artifact `flutter-apk-<run-number>-<short-sha>` containing:
  - `app-armeabi-v7a-release.apk` (32-bit ARM, older devices)
  - `app-arm64-v8a-release.apk` (64-bit ARM, most phones)
  - `app-x86_64-release.apk` (x86_64, emulators)
  - or a single `app-release.apk` when `--split-per-abi` is not used.
- Optional GitHub release when `release-tag` is set.

## How signing works

The composite action `.github/actions/android-release-signing`:

1. Decodes `ANDROID_KEYSTORE_BASE64` to `release.jks` in the Android
   application module (normally `android/app/release.jks`).
2. Writes `android/key.properties` with an absolute `storeFile` path,
   the passwords and the alias.
3. Reads the Android application module's `build.gradle.kts` or
   `build.gradle`. If it does not already reference `key.properties`, the
   action injects:
   - a `signingConfigs` entry named `release`,
   - a `buildTypes.release` signing assignment,
   - the `key.properties` loader, and
   - for Kotlin DSL, the `java.util.Properties` import (inside a Kotlin DSL
     script `java` resolves to `Project.java`, so `java.util.Properties()`
     does not compile).

The patch is idempotent, supports Groovy and Kotlin DSL, and leaves projects
that already read `android/key.properties` completely untouched.

Safety rules:

- Builds execute the target repository's Gradle and Dart code while the signing
  keystore and `key.properties` are present on the runner. Only build
  repositories you trust; keep `sign: false` (the default) for untrusted code.
- If the project already declares a **custom release signing config that does
  not read `key.properties`**, the action fails instead of silently building
  with the wrong key. Make the project read `android/key.properties` (the
  absolute `storeFile` written by the action works with both `file()` and
  `rootProject.file()`), or sign outside this action.
- If `sign` is disabled, no secrets are read and Gradle keeps the project's
  default signing configuration (normally the debug key).
- Secrets are only exposed to the signing step and are never uploaded.

## Reusing the signing action

The action is a normal composite action and can be called from any workflow:

```yaml
- uses: your-org/your-repo/.github/actions/android-release-signing@main
  with:
    project-dir: .
    keystore-base64: ${{ secrets.ANDROID_KEYSTORE_BASE64 }}
    store-password: ${{ secrets.ANDROID_KEYSTORE_PASSWORD }}
    key-password: ${{ secrets.ANDROID_KEY_PASSWORD }}
    key-alias: ${{ secrets.ANDROID_KEY_ALIAS }}
```

## Build environment

- Runner: `ubuntu-24.04` (pinned, not `-latest`)
- Disk: `free-disk-space` step runs first to keep a Flutter Android build
  inside the runner's limits
- Java: Temurin, `17` by default
- Flutter: channel/version from the workflow inputs
- Android Gradle build executed by `flutter build apk --release`

## Troubleshooting

### "Android Gradle Plugin version is lower than Flutter's minimum"

Symptom: `assembleRelease` fails with

```
Your project's Android Gradle Plugin version (9.1.0) is lower than Flutter's
minimum supported version of Android Gradle Plugin version 9.1.1.
```

sometimes preceded by `Flutter support for your project's Gradle version ...`.

Cause: `flutter-version` was left empty, so the latest stable SDK was
installed (3.50.1 at the time of writing). That SDK requires Gradle >= 9.5.0
and AGP >= 9.1.1, while the project pins AGP 9.1.0 and Gradle 9.3.1.

Fix 1 — build with the SDK the project targets. Read the project's
`android/settings.gradle(.kts)` (AGP and Kotlin versions) and
`android/gradle/wrapper/gradle-wrapper.properties` (Gradle version), then pick
the Flutter release whose Android template ships exactly those versions:

- AGP 9.0.1 + Gradle 9.1.0 + Kotlin 2.3.20 → Flutter 3.44.x (e.g. `3.44.9`)
- AGP 9.1.0 + Gradle 9.3.1 + Kotlin 2.4.0 → Flutter 3.47.x (e.g. `3.47.9`)
- AGP 9.3.1 + Gradle 9.5.0 + Kotlin 2.4.20 → Flutter 3.50.x (e.g. `3.50.1`)

The project's own README or CI normally states the version it builds with.

Fix 2 — bypass the validation with `build-args`:

```
--split-per-abi --android-skip-build-dependency-validation
```

This only skips the version check; an incompatible Gradle/AGP pair can still
fail later.

Leaving `flutter-version` empty means "whatever stable is today", so a build
that works now can start failing later without any change in your repository.
Pin the version for anything you intend to reproduce.

### "No space left on device" while saving caches

Symptom: the build and the artifact upload succeed, then the post-job steps
fail while saving caches:

```
Cache Flutter
Error: No space left on device : '.../actions-runner/cached/.../_diag/blocks/...'
```

Cause: the Flutter SDK cache archive, the Gradle cache, the pub cache and the
APK outputs together exceed the runner's free space. GitHub-hosted
`ubuntu-24.04` runners start with roughly 14 GB free.

What this workflow does about it: `free-disk-space` (default `true`) removes
preinstalled toolchains the build never uses and typically frees 20 GB or more
before anything is downloaded.

If it still happens:

- Set `cache-flutter: false` to skip the largest archive, or `cache-pub: false`
  as well. The build itself is unaffected; it only downloads the SDK again on
  the next run.
- Set `build-args` to `--target-platform android-arm64` (without
  `--split-per-abi`) when you only need one ABI.
- A failed cache save does **not** invalidate the build: check the run summary
  for the uploaded `flutter-apk-*` artifact.

### Signing failures

`ANDROID_KEYSTORE_BASE64 is empty` means `sign` was enabled but the signing
secrets are missing. Add them under the exact names listed above (older
repositories may still use the shorter `KEYSTORE_BASE64` names) or dispatch
with `sign` disabled.

## Notes and limitations

- Only APK builds are produced; AAB publishing is not part of this workflow.
- The signing patch covers the common Flutter project layouts. Heavily
  customized Gradle builds (product flavors, multiple application modules,
  pre-existing custom release signing) may need to read `android/key.properties`
  themselves.
- More than one Android application module in a checkout is rejected rather
  than guessed.
- `gradle-properties` is appended, so it wins over values already present in
  the project's `android/gradle.properties`. Use it deliberately.
- The workflow needs `contents: write` only to publish an optional release.

## License

[MIT License](LICENSE)
