"""What AgnoGuard can test for a mobile product, in one place.

Mobile products have no web server: the sandbox never builds them, and the checks that need a
running web app (API, performance) need the app's backend as a Live URL instead.

- security: the source or package itself (manifests, secrets, dependencies). Always.
- deployment: build, signing and release readiness from the files. No target needed.
- ui: Maestro flows on an Android emulator or device. Android only: an iOS app needs a Mac
  with a simulator, and an app bundle (.aab) can't be installed without bundletool.
"""

from __future__ import annotations

from typing import Any

MOBILE_TYPES = frozenset({"mobile-app", "mobile-artifact"})
# Checks that read the source/package or drive a device, so they need no web target.
NO_TARGET_CHECKS = frozenset({"security", "deployment", "ui"})
# Frameworks whose source builds an Android app.
_ANDROID_FRAMEWORKS = {"Android", "React Native", "Expo", "Flutter", "Capacitor"}


def is_mobile(discovery: dict[str, Any] | None) -> bool:
    return (discovery or {}).get("applicationType") in MOBILE_TYPES


def web_part(discovery: dict[str, Any] | None) -> bool:
    """A hybrid project's web part is built and tested in a browser. An uploaded package (.apk) is the real
    app: it runs on the Android emulator, never as web files pulled out of it."""
    d = discovery or {}
    return bool(d.get("hybrid")) and d.get("applicationType") != "mobile-artifact"


def needs_target(discovery: dict[str, Any] | None, capability: str) -> bool:
    """False when a mobile check runs without a web target. A hybrid app (Capacitor/Ionic) is the exception for
    the UI check: its web part runs in the sandbox and is tested in a browser, so it needs that address."""
    if capability == "ui" and web_part(discovery):
        return True
    return not (is_mobile(discovery) and capability in NO_TARGET_CHECKS)


def android_ui_blocker(source_type: str | None, discovery: dict[str, Any] | None) -> str | None:
    """None when Android UI tests can run; otherwise the reason they can't."""
    if source_type == "ipa":
        return "iOS app · UI tests need a Mac with a simulator"
    if source_type == "aab":
        return "App bundle (.aab) · upload the .apk to run UI tests"
    if source_type == "apk":
        return None
    frameworks = set((discovery or {}).get("frameworks") or [])
    if frameworks & _ANDROID_FRAMEWORKS:
        return None
    if "iOS" in frameworks:
        return "iOS app · UI tests need a Mac with a simulator"
    return "No Android app found"
