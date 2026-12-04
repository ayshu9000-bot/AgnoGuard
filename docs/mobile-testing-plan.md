# Mobile application testing: plan (corrected)

Status: implemented on 30 November 2026. This document replaces the first draft of the plan.
The section **Corrections to the first draft** lists what was wrong in it.

## Goal

AgnoGuard accepts mobile apps the same way as web apps and tests what can really be tested,
reporting **blocked** (with the reason) for anything it can't run. It never reports a pass for a
check that didn't run.

| Input | Accepted as | Security | Deployment | UI (Maestro) | API / Performance |
|---|---|---|---|---|---|
| Android, React Native, Expo or Flutter source (.zip / GitHub) | `mobile-app` | yes | build + release signing setup | Android emulator; app must already be installed | backend Live URL only |
| iOS-only source (Xcode, Podfile) | `mobile-app` | yes | build setup | blocked: needs a Mac | backend Live URL only |
| `.apk` | `mobile-artifact` | compiled manifest | v1 and v2/v3 signing | Android emulator; installed by adb | backend Live URL only |
| `.aab` | `mobile-artifact` | permissions only: protobuf manifest is reported as not checked | JAR signing | blocked: upload the .apk | backend Live URL only |
| `.ipa` | `mobile-artifact` | Info.plist (App Transport Security) | code signature, provisioning profile | blocked: needs a Mac | backend Live URL only |

## Design

**Rules in one place:** `backend/app/products/mobile.py`
- `MOBILE_TYPES`, `is_mobile()`.
- `needs_target(discovery, check)`: security, deployment and UI need no web target for mobile.
- `android_ui_blocker(source_type, discovery)`: why Android UI tests can't run, or None.

These rules are used by capabilities (`products/service.py`), check states (`assessments.py`), the
test runner (`testing/service.py`), the sandbox (`NO_WEB_SERVER` includes both mobile types, so
no Docker build is attempted) and the planner prompt (`planner.py`).

**Intake:** `products/intake.py`, `products/service.py`
- `validate_mobile_artifact()` checks the package's required entries. A file corrupted in
  transfer is rejected as "Not a valid .apk package".
- Packages are unpacked with `safe_extract_zip(..., unwrap=False)`. An `.ipa` holds only
  `Payload/`, and unwrapping it would hide the app (it used to be classified as a *library*).
- The original package is kept as `workspace/<product>/artifact.<ext>` for signing checks and
  installation.

**Manifest reader:** `testing/adapters/android_manifest.py`
- Reads plain XML (source) and compiled binary XML (APK: UTF-16/UTF-8 string pool, typed
  booleans, attribute names from the resource-ID map when shrinking removed them).
- Returns None for app-bundle (protobuf) manifests, so callers report them as not checked.
  It does not guess.

**Security:** `testing/adapters/mobile_security.py`
- Per component, not per file: `debuggable`, `usesCleartextTraffic`, `allowBackup`, exported
  components without `android:permission`. The launcher activity is excluded. Components with
  an intent filter count as exported by default when targetSdk < 31.
- Sensitive runtime permissions. iOS `NSAllowsArbitraryLoads` in the app's own Info.plist
  (frameworks and extensions are ignored). Test and debug source sets are skipped.
- Unreadable manifests produce a **blocked** `MOBILE-UNREAD` result. No manifest at all produces
  **blocked** `MOBILE-NONE`.
- Runs inside the security check together with Semgrep, Gitleaks, OSV-Scanner and Trivy. Compiled
  code (.dex, Mach-O) is not decompiled.

**UI:** `testing/adapters/mobile_ui_adapter.py`
- Android only. Uses `.maestro/*.yaml` from the repository. Otherwise the configured AI model
  (`ai_client.chat`) drafts a smoke flow for the app's **real** package name, read from the
  manifest or Gradle `applicationId`.
- Blocked, with the reason, when there's no Maestro CLI, no `adb` device, no flow, an iOS app or
  an `.aab`.
- Installs the uploaded `.apk` with `adb install` and reports a failed install as a failure.
  Without an `.apk`, the app must already be on the device.

**Deployment:** `testing/adapters/deployment_adapter.py`
- Packages: signing as described in the table above. A v2/v3 signing block counts as signed,
  because modern APKs have nothing in META-INF.
- Source: build setup found (Gradle, Flutter, Xcode, React Native/Expo), a release
  `signingConfig`, and a `versionCode`.

**Frontend:** the upload accepts `.zip,.apk,.aab,.ipa`. Products show a phone icon for packages.

## Corrections to the first draft

1. **IPA unpacking.** Unwrapping the single `Payload/` folder made every `.ipa` a *library*. Fixed with `unwrap=False`.
2. **Compiled manifests.** "Binary AXML strings/text" regex matching finds nothing in a real APK: strings are UTF-16 and `true` is a typed integer. Replaced by a real reader.
3. **AI flows.** The adapter called `ai_client.ask()`, which doesn't exist, so generation always failed. It now uses `chat()` and writes the real app id instead of `com.example.app`.
4. **Exported components.** The check looked for `permission=` anywhere in the file, so one protected component hid every open one. It now checks each component.
5. **Signing.** Only v1 (`META-INF/*.RSA`) was recognised, so v2/v3-only APKs counted as unsigned. Any `Info.plist` counted as a signed IPA. Both fixed.
6. **Deployment availability.** The deployment check was marked "ready" in the plan but still required a running app or URL. It no longer needs a target for mobile.
7. **Sandbox.** Mobile products triggered a Docker web build. They are now in `NO_WEB_SERVER`.
8. **Planner.** Its prompt told the AI that mobile apps can't be tested. Updated.
9. **Platform scope.** The draft implied iOS and `.aab` UI testing. Maestro over `adb` is Android only: iOS needs a Mac with a simulator, and `.aab` needs bundletool.
10. **Verification.** The listed tests didn't cover mobile, and the mobile test used a plain-text "APK" manifest. See below.

## Verification

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest tests/test_mobile_formats.py tests/test_mobile_pipeline.py -q
```

- `test_mobile_formats.py` encodes manifests in the real compiled format (including shrunk
  attribute names) and covers: findings from a binary manifest, the per-component exported
  rule, the Android 12 default, `.aab` reported as not checked, IPA recognition and signing,
  v2-only APK signing, the AI flow's app id, blocked UI without Maestro or a device, and which
  checks need a target.
- Still to do by hand: one real, uncorrupted APK and IPA through *Add Product*, and one
  Maestro run on an Android emulator. No emulator or Maestro was available on the development
  PC.

## Known limits

- No decompiling of `.dex` or Mach-O code. Secrets inside compiled code aren't found.
- `.aab` manifest flags aren't checked (protobuf). Upload the `.apk` for those.
- The autonomous Orchestrator's QA runtime stage hasn't been changed for mobile yet. It follows
  the same capability rules, but hasn't been run end to end with a mobile product.
