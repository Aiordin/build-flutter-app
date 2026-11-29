# Flutter APK 构建器

从**任意 Flutter 仓库**构建 release APK，可选择用你自己的 keystore 签名，仅手动触发。

[English](README.md)

手动的通用 Flutter 构建工作流：

## 工作内容

1. 检出本工作流所在仓库（用于加载签名 Action）。
2. 按你指定的分支、标签或提交，检出目标 Flutter 仓库。
3. 启用签名时，还原 release keystore 并接入 Android 构建。
4. 执行 `flutter build apk --release`（默认按 ABI 拆分）。
5. 将 APK 上传为工作流产物，并可选地发布 GitHub Release。

触发器只有一个：`workflow_dispatch`。没有 `schedule`，没有 `push`，没有标签监听，
也没有“自动构建上游最新 release”的逻辑。

## 快速开始

1. 将 `.github/workflows/build-flutter-apk.yml`、`.github/actions/android-release-signing/`
   和 `LICENSE` 复制到你的仓库，或直接以本仓库为模板。
2. （可选）配置下文的签名 Secrets，触发时把 `sign` 设为 `true` 即可启用签名。
3. 打开 **Actions → Build Flutter APK → Run workflow**。
4. 在运行页面下载 APK（若填写了 tag，也可从 Release 下载）。

### Secrets

仅在启用签名（`sign`，默认关闭）时需要：

- **`ANDROID_KEYSTORE_BASE64`** — release keystore（`.jks` / `.p12`）的 base64
- **`ANDROID_KEYSTORE_PASSWORD`** — keystore 密码
- **`ANDROID_KEY_PASSWORD`** — key 密码（通常与上面相同）
- **`ANDROID_KEY_ALIAS`** — key 别名

可选：

- **`SOURCE_TOKEN`** — 对目标仓库有读权限的令牌。构建**私有**仓库（且不是当前仓库）时
  必须提供；未设置时回退到 `GITHUB_TOKEN`。

生成 keystore 并编码：

```bash
keytool -genkeypair -v -keystore release.jks -alias release \
  -keyalg RSA -keysize 2048 -validity 10000
base64 -w0 release.jks > release.jks.b64     # Linux
base64 -i release.jks -o release.jks.b64     # macOS
```

将 `release.jks.b64` 的内容填入 `ANDROID_KEYSTORE_BASE64`。请妥善保管 keystore 和密码：
一旦丢失，之后发布的更新将无法覆盖安装已有的应用。

## 输入参数

所有参数均为可选；留空时使用下列默认行为。

- **`repository`** — 要构建的仓库，格式 `owner/repo`。留空则构建当前运行工作流的仓库。
- **`ref`** — 分支、标签或提交 SHA。留空则构建目标仓库的默认分支；若 `repository` 也为空，
  则构建触发工作流时选中的提交。
- **`project-path`** — 仓库内的 Flutter 工程目录，例如 `app`。留空表示仓库根目录。
- **`flutter-channel`** — `stable`（默认）或 `beta`。
- **`flutter-version`** — 精确的 Flutter SDK 版本，例如 `3.35.2`。留空则使用所选通道的最新版本。
- **`java-version`** — Android 构建使用的 JDK 版本，默认 `17`。
- **`build-args`** — 追加到 `flutter build apk --release` 的参数，默认 `--split-per-abi`。
  删除该参数即可得到单个 `app-release.apk`。
- **`sign`** — 是否使用 keystore Secrets 签名，默认 `false`。默认构建沿用项目原有的
  签名配置（通常是 debug 密钥）；需要签名时显式设为 `true`。
- **`gradle-properties`** — 追加到 `android/gradle.properties` 的额外 Gradle 属性
  （每行一个 `KEY=VALUE`），常用于限制 CI 内存。
- **`release-tag`** — 使用该标签创建或更新 GitHub Release 并附加 APK。留空则只上传工作流产物。
  Release 创建在**运行工作流的仓库**中，而不是被构建的仓库。
- **`free-disk-space`** — 构建前释放 runner 磁盘空间，默认 `true`。会删除本工作流用不到的预装 SDK
  （dotnet、GHC、CodeQL、旧版 Android NDK、Docker 镜像）。在自建 runner 上若这些空间另有用处，请关闭。
- **`cache-flutter`** — 是否缓存 Flutter SDK，默认 `true`。该缓存归档很大，磁盘不足导致保存失败时可关闭。
- **`cache-pub`** — 是否缓存 pub 依赖，默认 `true`。相比 SDK 归档小得多，性价比高。

## 构建产物

- 工作流产物 `flutter-apk-<运行编号>-<短 SHA>`，包含：
  - `app-armeabi-v7a-release.apk`（32 位 ARM，老旧设备）
  - `app-arm64-v8a-release.apk`（64 位 ARM，绝大多数手机）
  - `app-x86_64-release.apk`（x86_64，模拟器）
  - 未使用 `--split-per-abi` 时则为单个 `app-release.apk`。
- 设置 `release-tag` 时，额外生成 GitHub Release。

## 签名实现方式

复合 Action `.github/actions/android-release-signing` 会：

1. 将 `ANDROID_KEYSTORE_BASE64` 解码为 Android 应用模块下的 `release.jks`
   （通常是 `android/app/release.jks`）。
2. 写入 `android/key.properties`，其中 `storeFile` 为绝对路径，并包含密码与别名。
3. 读取 Android 应用模块的 `build.gradle.kts` 或 `build.gradle`。若其中尚未引用
   `key.properties`，则注入：
   - 名为 `release` 的 `signingConfigs`；
   - `buildTypes.release` 的签名配置；
   - `key.properties` 的加载代码；
   - Kotlin DSL 所需的 `java.util.Properties` 导入（在 Kotlin DSL 脚本中 `java`
     会解析为 `Project.java`，因此 `java.util.Properties()` 无法编译）。

补丁是幂等的，同时支持 Groovy 与 Kotlin DSL；已经读取 `android/key.properties`
的项目会被完全保持原样。

安全规则：

- 构建会在 runner 上执行目标仓库的 Gradle 与 Dart 代码，此时签名 keystore 和
  `key.properties` 已存在于磁盘。请只构建你信任的仓库；构建不可信代码时保持
  `sign: false`（默认值）。
- 如果项目已声明**自定义 release 签名配置但未读取 `key.properties`**，Action 会直接失败，
  而不是悄悄用错密钥构建。请让项目读取 `android/key.properties`（Action 写入的绝对
  `storeFile` 同时兼容 `file()` 与 `rootProject.file()`），或在本 Action 之外完成签名。
- 当 `sign` 关闭时不读取任何 Secrets，Gradle 保持项目原有的签名配置（通常是 debug 密钥）。
- Secrets 只暴露给签名步骤，不会出现在任何上传产物中。

## 在其他仓库复用签名 Action

该 Action 是普通的复合 Action，可在任意工作流中调用：

```yaml
- uses: your-org/your-repo/.github/actions/android-release-signing@main
  with:
    project-dir: .
    keystore-base64: ${{ secrets.ANDROID_KEYSTORE_BASE64 }}
    store-password: ${{ secrets.ANDROID_KEYSTORE_PASSWORD }}
    key-password: ${{ secrets.ANDROID_KEY_PASSWORD }}
    key-alias: ${{ secrets.ANDROID_KEY_ALIAS }}
```

## 构建环境

- Runner：`ubuntu-24.04`（固定版本，不使用 `-latest`）
- 磁盘：先执行 `free-disk-space` 步骤，保证 Flutter Android 构建在 runner 容量之内
- Java：Temurin，默认 `17`
- Flutter：通道与版本由工作流输入决定
- Android Gradle 构建通过 `flutter build apk --release` 执行

## 故障排查

### 「Android Gradle Plugin version is lower than Flutter's minimum」

症状：`assembleRelease` 失败并提示

```
Your project's Android Gradle Plugin version (9.1.0) is lower than Flutter's
minimum supported version of Android Gradle Plugin version 9.1.1.
```

有时前面还会有 `Flutter support for your project's Gradle version ...`。

原因：`flutter-version` 留空，于是安装了最新的 stable SDK（撰写时为 3.50.1）。
该 SDK 要求 Gradle >= 9.5.0、AGP >= 9.1.1，而项目锁定的是 AGP 9.1.0 与 Gradle 9.3.1。

解法一 —— 用项目本身支持的 SDK 构建。查看项目的 `android/settings.gradle(.kts)`
（AGP 与 Kotlin 版本）和 `android/gradle/wrapper/gradle-wrapper.properties`
（Gradle 版本），再选 Android 模板恰好是这组版本的 Flutter 发行版：

- AGP 9.0.1 + Gradle 9.1.0 + Kotlin 2.3.20 → Flutter 3.44.x（如 `3.44.9`）
- AGP 9.1.0 + Gradle 9.3.1 + Kotlin 2.4.0 → Flutter 3.47.x（如 `3.47.9`）
- AGP 9.3.1 + Gradle 9.5.0 + Kotlin 2.4.20 → Flutter 3.50.x（如 `3.50.1`）

项目自己的 README 或 CI 通常也会写明它使用的版本。

解法二 —— 用 `build-args` 绕过校验：

```
--split-per-abi --android-skip-build-dependency-validation
```

这只是跳过版本检查，Gradle 与 AGP 真不兼容时仍会在后续步骤失败。

`flutter-version` 留空意味着「用当下最新的 stable」，所以现在能过的构建，
过段时间可能在仓库毫无改动的情况下失败。需要可复现的构建就固定版本。

### 保存缓存时「No space left on device」

症状：构建与产物上传已经成功，随后 post 步骤在保存缓存时报错：

```
Cache Flutter
Error: No space left on device : '.../actions-runner/cached/.../_diag/blocks/...'
```

原因：Flutter SDK 缓存归档、Gradle 缓存、pub 缓存与 APK 产物加起来超过了 runner 剩余空间。
GitHub 托管的 `ubuntu-24.04` runner 初始可用空间约 14 GB。

本工作流的应对：`free-disk-space`（默认 `true`）会在下载任何东西前删除构建用不到的预装工具链，
通常可释放 20 GB 以上。

若仍然出现：

- 设 `cache-flutter: false` 跳过最大的归档，或连 `cache-pub: false` 一起关掉。不影响构建结果，
  只是下次运行需要重新下载 SDK。
- 只用一个 ABI 时，把 `build-args` 改成 `--target-platform android-arm64`（不要 `--split-per-abi`）。
- 缓存保存失败**不会**影响构建产物：请在运行摘要中确认 `flutter-apk-*` 产物是否已上传。

### 签名相关失败

出现 `ANDROID_KEYSTORE_BASE64 is empty` 说明启用了 `sign` 但没有签名 Secrets。
请按上文列出的名称添加（旧仓库可能还在用更短的 `KEYSTORE_BASE64` 等名字），
或触发时关闭 `sign`。

## 说明与限制

- 仅生成 APK，不包含 AAB 发布流程。
- 签名补丁覆盖常见的 Flutter 工程结构。高度定制的 Gradle 构建（product flavor、
  多个应用模块、已有的自定义 release 签名）可能需要项目自行读取 `android/key.properties`。
- 检出内容中存在多个 Android 应用模块时，Action 会直接报错而不会猜测。
- `gradle-properties` 采用追加方式，因此会覆盖项目 `android/gradle.properties` 中已有的同名值，
  请按需使用。
- 工作流仅在发布可选 Release 时需要 `contents: write` 权限。

## 许可证

[MIT License](LICENSE)
