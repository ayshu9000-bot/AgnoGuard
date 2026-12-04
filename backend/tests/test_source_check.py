"""Problems with an upload are found and explained before any build is tried.

The test environment has no AI key, so explanations come from the built-in rules; the AI path
uses the same input and storage (see test_explain.py for the AI call itself).
"""

import time
import zipfile
from io import BytesIO

from app.products import source_check

from .conftest import make_zip, wait_ready
from .test_mobile_formats import RISKY_APP, axml


def _upload(client, data: bytes, filename: str = "upload.zip"):
    r = client.post(
        "/api/v1/products/zip",
        files={"file": (filename, data, "application/zip")},
        data={"name": "Upload", "environment": "development", "riskTier": "tier_3", "checks": "security,ui", "ownerEmail": "o@example.com"},
    )
    assert r.status_code == 201, r.text
    return wait_ready(client, r.json()["id"])


def _wait_intake_explanation(client, pid, timeout=15):
    deadline = time.time() + timeout
    while time.time() < deadline:
        e = client.get(f"/api/v1/products/{pid}").json()["intakeExplanation"]
        if e and e["status"] != "pending":
            return e
        time.sleep(0.2)
    raise AssertionError("no intake explanation")


def _apk_bytes() -> bytes:
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("AndroidManifest.xml", axml(RISKY_APP))
        z.writestr("classes.dex", b"dex\n035\0")
    return buf.getvalue()


def test_an_apk_inside_a_zip_is_tested_as_the_apk(client):
    p = _upload(client, make_zip({"app-debug.apk": _apk_bytes(), "__MACOSX/._app-debug.apk": b"junk"}))
    assert p["status"] == "ready"
    assert p["sourceType"] == "apk"
    assert p["discovery"]["applicationType"] == "mobile-artifact"
    assert p["sourceIssues"] == [] and p["intakeExplanation"] is None
    assert p["sandbox"]["needed"] is False and "Mobile" in p["sandbox"]["detail"]
    client.delete(f"/api/v1/products/{p['id']}")


def test_a_damaged_apk_inside_a_zip_fails_with_the_reason(client):
    p = _upload(client, make_zip({"app.apk": b"PK\x03\x04 not really a zip"}))
    assert p["status"] == "failed" and "app.apk" in p["statusDetail"] and "damaged" in p["statusDetail"]
    e = _wait_intake_explanation(client, p["id"])
    assert e["status"] == "done" and e["model"] == "Built-in rules" and e["content"]["fix"]
    client.delete(f"/api/v1/products/{p['id']}")


def test_an_upload_with_no_code_is_explained_not_silent(client):
    p = _upload(client, make_zip({"notes/readme.bin": b"\x00\x01\x02"}))
    # Stopped here: the user is told, and nothing is built, tested or handed to an agent.
    assert p["status"] == "failed" and "No code files were found in the uploaded file" in p["statusDetail"]
    assert "repository" not in p["statusDetail"]
    assert client.get(f"/api/v1/products/{p['id']}/test-runs").json()["items"] == []
    refused = client.post(f"/api/v1/products/{p['id']}/test-runs", json={"capability": "security", "options": {}})
    assert refused.status_code == 409 and "No code files" in refused.text
    codes = [i["code"] for i in p["sourceIssues"]]
    assert "no-source" in codes
    assert p["sandbox"]["needed"] is False and p["sandbox"]["detail"].startswith("Nothing to build")
    e = _wait_intake_explanation(client, p["id"])
    assert e["content"]["title"] == "No source code AgnoGuard recognises"
    # Asking again works and is audited.
    r = client.post(f"/api/v1/products/{p['id']}/source/explain")
    assert r.status_code == 200, r.text
    client.delete(f"/api/v1/products/{p['id']}")


def test_a_normal_app_has_no_upload_problems(client):
    from .conftest import SAMPLE_APP

    p = _upload(client, make_zip(SAMPLE_APP))
    assert p["sourceIssues"] == [] and p["intakeExplanation"] is None
    assert client.post(f"/api/v1/products/{p['id']}/source/explain").status_code == 409
    client.delete(f"/api/v1/products/{p['id']}")


def test_issue_rules(tmp_path):
    (tmp_path / "inner.zip").write_bytes(b"PK")
    issues = source_check.find_issues({"fileCount": 1, "applicationType": "library"}, tmp_path)
    assert [i["code"] for i in issues] == ["nested-archive", "no-source"]
    code_only = {"fileCount": 3, "applicationType": "library", "languages": [{"name": "Python"}]}
    assert [i["code"] for i in source_check.find_issues(code_only, None)] == ["nothing-to-run"]
    assert source_check.find_issues({"fileCount": 0}, None)[0]["code"] == "empty"


def test_blocking_reason_names_what_the_user_gave():
    found = {"sourceIssues": [{"code": "no-source", "severity": "error", "detail": "x"}]}
    upload, repo = source_check.blocking_reason("zip", found), source_check.blocking_reason("github", found)
    assert "uploaded file" in upload and "repository" not in upload
    assert "repository" in repo and "link and branch" in repo and "Upload a ZIP" not in repo
    assert source_check.blocking_reason("zip", {"sourceIssues": [{"code": "nothing-to-run", "severity": "info"}]}) is None


def test_a_dockerfile_alone_is_still_something_to_test(tmp_path):
    (tmp_path / "Dockerfile").write_text("FROM nginx")
    found = {"fileCount": 1, "containerFiles": ["Dockerfile"], "applicationType": "unknown"}
    assert "no-source" not in [i["code"] for i in source_check.find_issues(found, tmp_path)]
