import json
import zipfile
from pathlib import Path

from app.products.discovery import analyze
from app.products.intake import safe_extract_zip, validate_mobile_artifact
from app.testing.adapters import deployment_adapter, mobile_security, ui_adapter
from app.testing.adapters.base import RunContext


def test_mobile_apk_end_to_end(tmp_path: Path) -> None:
    apk = tmp_path / "app.apk"
    with zipfile.ZipFile(apk, "w") as zf:
        zf.writestr(
            "AndroidManifest.xml",
            '<manifest><application android:debuggable="true" android:usesCleartextTraffic="true" /></manifest>',
        )
        zf.writestr("classes.dex", b"dex\n035\x00")

    info = validate_mobile_artifact(apk, "apk")
    assert info["artifactType"] == "apk"
    assert info["dexCount"] == 1

    root = safe_extract_zip(apk, tmp_path / "extracted")
    disc = analyze(root)
    assert disc["applicationType"] == "mobile-artifact"

    work = tmp_path / "work"
    work.mkdir()
    ctx = RunContext(
        run_id="run_001122334455",
        target_url="mobile app",
        options={},
        work_dir=work,
        product_root=root,
        discovery=disc,
        should_cancel=lambda: False,
    )
    res, art = mobile_security.scan_mobile(ctx)
    codes = {r.code for r in res}
    assert "MOBILE-DEBUGGABLE" in codes
    assert "MOBILE-CLEARTEXT" in codes
    assert art is not None and art["name"] == "mobile-security.log"

    ui_out = ui_adapter.UiAdapter().run(ctx)
    assert ui_out.tool == "maestro"
    assert ui_out.status in ("blocked", "completed")

    dep_out = deployment_adapter.DeploymentAdapter().run(ctx)
    assert dep_out.status == "completed"
    assert any(r.code == "DEP-MOBILE-SIGN" for r in dep_out.results)


def test_react_native_discovery(tmp_path: Path) -> None:
    rn = tmp_path / "rn_app"
    rn.mkdir()
    (rn / "package.json").write_text(json.dumps({"dependencies": {"react-native": "0.74.0"}}))
    disc = analyze(rn)
    assert disc["applicationType"] == "mobile-app"
    assert "React Native" in disc["frameworks"]
