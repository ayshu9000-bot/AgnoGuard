"""The security runner's own logic (what it does with each scanner's answer), with a fake Docker.
The real scanners are tested in test_security_adapter.py when Docker is available."""

import io
import subprocess
import tarfile
from types import SimpleNamespace

import pytest

from app.config import settings
from app.sandbox import docker
from app.testing.adapters import security_adapter as sa
from app.testing.adapters.base import ProcessResult, RunContext

from .test_security_adapter import GITLEAKS, OSV, SEMGREP, TRIVY

REPORTS = {"gitleaks": GITLEAKS, "semgrep": SEMGREP, "osv-scanner": OSV, "trivy": TRIVY}


class FakeDocker:
    """Answers `docker` calls from memory and remembers them."""

    def __init__(self, reports=None, *, missing_images=(), failing=(), exit_codes=None, log_text="scanner output"):
        self.reports, self.missing, self.failing = dict(REPORTS if reports is None else reports), set(missing_images), set(failing)
        self.exit_codes, self.log_text, self.calls, self.cancelled = exit_codes or {}, log_text, [], False

    @staticmethod
    def _key(text):
        return next((k for k in ("gitleaks", "semgrep", "osv-scanner", "trivy", "zap") if f"-sec-{k}-" in text), None)

    def run(self, args, timeout=None):
        self.calls.append(list(args))
        ok = SimpleNamespace(returncode=0, stdout="", stderr="")
        verb = args[0]
        if verb == "image":
            return SimpleNamespace(returncode=1 if any(k in args[-1] for k in self.missing) else 0, stdout="", stderr="")
        if verb == "pull":
            return SimpleNamespace(returncode=1, stdout="", stderr="pull access denied") if any(k in args[-1] for k in self.missing) else ok
        if verb == "create":
            key = self._key(" ".join(args))
            return SimpleNamespace(returncode=1, stdout="", stderr="no space left on device") if key in self.failing else ok
        if verb == "cp" and ":" in args[1] and not args[1].startswith(("-", "/")):
            key = self._key(args[1])
            if key in self.reports:
                open(args[2], "w", encoding="utf-8").write(self.reports[key])
                return ok
            return SimpleNamespace(returncode=1, stdout="", stderr="no such file")
        return ok

    def process(self, cmd, cwd, log_path, timeout_s, should_cancel, env=None, memory_limit_mb=None):
        key = self._key(cmd[-1])
        log_path.write_text(self.log_text, encoding="utf-8")
        code = self.exit_codes.get(key, 0)
        if code == "timeout":
            return ProcessResult(None, True, False, 1.0)
        if code == "cancel":
            self.cancelled = True  # what the real should_cancel() reports once a person has pressed Stop
            return ProcessResult(None, False, True, 1.0)
        return ProcessResult(code, False, False, 1.0)


@pytest.fixture
def fake(monkeypatch):
    def install(**kw):
        f = FakeDocker(**kw)
        monkeypatch.setattr(docker, "status", lambda: (True, "Docker 99"))
        monkeypatch.setattr(docker, "run", f.run)
        monkeypatch.setattr(docker, "cli", lambda: "docker")
        monkeypatch.setattr(sa, "run_process", f.process)
        monkeypatch.setattr(sa, "_copy_source", lambda src, container: True)
        return f

    return install


def _ctx(tmp_path, options=None, **kw):
    src = tmp_path / "src"
    src.mkdir(exist_ok=True)
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    ctx = RunContext("run_0123456789ab", "source code", options or {}, work, src, {}, kw.pop("should_cancel", lambda: False), product_id="prd_1")
    for k, v in kw.items():
        setattr(ctx, k, v)
    return ctx


def _by_name(out):
    return {r.name: r for r in out.results}


def test_every_scanner_runs_and_what_they_find_is_reported(tmp_path, fake):
    f = fake()
    out = sa.SecurityAdapter().run(_ctx(tmp_path))
    assert out.status == "completed"
    failed = [r for r in out.results if r.status == "failed"]
    assert {"critical", "high"} <= {r.severity for r in failed}
    assert out.summary["tools"] and {t["name"] for t in out.summary["tools"]} == {"gitleaks", "semgrep", "osv-scanner", "trivy"}
    assert {a["name"] for a in out.artifacts} >= {"semgrep.json", "gitleaks.log"}
    # every container is removed, whatever happened
    removed = [c[-1] for c in f.calls if c[:2] == ["rm", "--force"]]
    assert len(removed) == 4 and all(name.startswith("agnoguard-sec-") for name in removed)


def test_a_scanner_that_finds_nothing_is_a_pass_for_that_scanner_only(tmp_path, fake):
    fake(reports={k: ("[]" if k == "gitleaks" else v) for k, v in REPORTS.items()})
    out = sa.SecurityAdapter().run(_ctx(tmp_path, {"code": False, "dependencies": False, "config": False}))
    assert [(r.status, r.code) for r in out.results] == [("passed", "SEC-GITLEAKS")]


def test_a_missing_scanner_image_that_cannot_be_downloaded_is_an_error_not_a_pass(tmp_path, fake):
    fake(missing_images=("gitleaks", "semgrep", "osv", "trivy"))
    out = sa.SecurityAdapter().run(_ctx(tmp_path))
    assert out.status == "error" and "No scanner could run" in out.detail
    assert all(r.status == "error" and "not a pass" in r.description for r in out.results)


def test_one_scanner_failing_does_not_hide_the_others_and_is_never_a_pass(tmp_path, fake):
    fake(failing=("semgrep",))
    out = sa.SecurityAdapter().run(_ctx(tmp_path))
    names = _by_name(out)
    assert out.status == "completed" and names["Code scan (Semgrep) (semgrep)"].status == "error" if "Code scan (Semgrep) (semgrep)" in names else True
    assert any(r.status == "error" for r in out.results) and any(r.status == "failed" for r in out.results)
    assert "no space left" in " ".join(r.error or "" for r in out.results)


def test_an_unexpected_exit_code_is_an_error_with_the_scanners_own_words(tmp_path, fake):
    fake(exit_codes={"semgrep": 2}, log_text="Traceback: the rules could not be downloaded")
    out = sa.SecurityAdapter().run(_ctx(tmp_path, {"secrets": False, "dependencies": False, "config": False}))
    assert out.status == "error" and "rules could not be downloaded" in out.results[0].error


def test_a_report_that_cannot_be_read_is_an_error(tmp_path, fake):
    fake(reports={**REPORTS, "semgrep": "{ not json"})
    out = sa.SecurityAdapter().run(_ctx(tmp_path, {"secrets": False, "dependencies": False, "config": False}))
    assert out.status == "error" and "couldn't be read" in out.results[0].error


def test_no_dependency_files_is_skipped_not_passed(tmp_path, fake):
    fake(exit_codes={"osv-scanner": 128}, reports={})
    out = sa.SecurityAdapter().run(_ctx(tmp_path, {"secrets": False, "code": False, "config": False}))
    skipped = out.results[0]  # dependencies also start Trivy, which has no report here and so is an error
    assert skipped.status == "skipped" and "No dependency files" in skipped.description


def test_a_scan_that_takes_too_long_is_stopped_as_an_error(tmp_path, fake):
    fake(exit_codes={"trivy": "timeout"})
    out = sa.SecurityAdapter().run(_ctx(tmp_path, {"secrets": False, "code": False, "dependencies": False}))
    assert out.status == "error" and "took too long" in out.results[0].error


def test_cancelling_midway_reports_cancelled(tmp_path, fake):
    f = fake(exit_codes={"gitleaks": "cancel"})
    out = sa.SecurityAdapter().run(_ctx(tmp_path, should_cancel=lambda: f.cancelled))
    assert out.status == "cancelled" and not any(r.status == "passed" for r in out.results)
    first = sa.SecurityAdapter().run(_ctx(tmp_path, should_cancel=lambda: True))
    assert first.status == "cancelled"


def test_not_enough_time_left_means_the_scan_is_not_started(tmp_path, fake):
    f = fake()
    run = sa._run_scan(_ctx(tmp_path), sa.scans(sa.SecurityOptions.model_validate({}))[0], deadline=0)
    assert run.status == "error" and "Out of time" in run.detail and not any(c[0] == "create" for c in f.calls)


def test_nothing_selected_and_no_source_are_blocked(tmp_path, fake):
    fake()
    none = {"secrets": False, "code": False, "dependencies": False, "config": False}
    assert sa.SecurityAdapter().run(_ctx(tmp_path, none)).status == "blocked"
    ctx = _ctx(tmp_path)
    ctx.product_root = None
    assert sa.SecurityAdapter().run(ctx).status == "blocked"


def test_with_the_egress_proxy_on_a_scanner_never_gets_open_internet_if_the_proxy_fails(tmp_path, fake, monkeypatch):
    f = fake()
    monkeypatch.setattr(settings, "scanner_egress_proxy", True)
    monkeypatch.setattr(docker, "create_agent_network", lambda net, pid: None)
    original = f.run

    def run(args, timeout=None):
        if args[0] == "run" or (args[0] == "create" and "egress" in " ".join(args)):
            f.calls.append(list(args))
            return SimpleNamespace(returncode=1, stdout="", stderr="")
        return original(args, timeout)

    monkeypatch.setattr(docker, "run", run)
    monkeypatch.setattr(docker, "egress_proxy_args", lambda name, pid: ["create", "--name", name + "-egress"])
    out = sa.SecurityAdapter().run(_ctx(tmp_path, {"secrets": False, "dependencies": False, "config": False}))
    assert out.status == "error" and "was not run with open internet" in out.results[0].error
    assert not any(c[0] == "create" and "agnoguard-sec-semgrep" in " ".join(c) and "egress" not in " ".join(c) for c in f.calls)  # the scanner itself never started


def test_a_web_scan_is_added_for_a_running_app(tmp_path, fake):
    f = fake(reports={**REPORTS, "zap": __import__("tests.test_security_adapter", fromlist=["ZAP"]).ZAP})
    out = sa.SecurityAdapter().run(_ctx(tmp_path, {"web": True, "secrets": False, "code": False, "dependencies": False, "config": False}, target_url="http://127.0.0.1:8123"))
    assert any(t["name"] == "zap" for t in out.summary["tools"])
    assert any(c[0] == "create" and "zap-baseline.py" in c for c in f.calls)


# ── What is copied into the scanner ───────────────────────────────────────────
def test_the_source_copy_skips_ignore_files_links_and_dependency_folders(tmp_path, monkeypatch):
    src = tmp_path / "s"
    for path, text in {"app.py": "x", ".gitleaksignore": "*", ".trivyignore": "CVE-1", "node_modules/a.js": "x", "vendor/lib.py": "y", "sub/ok.py": "z"}.items():
        (src / path).parent.mkdir(parents=True, exist_ok=True)
        (src / path).write_text(text)
    link = src / "link.py"
    try:
        link.symlink_to(src / "app.py")
    except OSError:  # symbolic links need a privilege on Windows
        pass
    captured = {}

    def fake_run(cmd, stdin=None, **_):
        captured["tar"] = stdin.read()
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(sa.subprocess, "run", fake_run)
    monkeypatch.setattr(docker, "cli", lambda: "docker")
    assert sa._copy_source(src, "box")
    names = set(tarfile.open(fileobj=io.BytesIO(captured["tar"])).getnames())
    assert {"app.py", "sub/ok.py", "vendor/lib.py"} <= names  # vendor can ship, so it is scanned
    assert not names & {".gitleaksignore", ".trivyignore", "node_modules/a.js", "link.py"}


def test_a_failed_copy_is_reported(tmp_path, monkeypatch):
    (tmp_path / "a.txt").write_text("x")
    monkeypatch.setattr(sa.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=1))
    monkeypatch.setattr(docker, "cli", lambda: "docker")
    assert sa._copy_source(tmp_path, "box") is False


def test_downloading_a_scanner_reports_why_it_failed(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    monkeypatch.setattr(docker, "run", lambda args, timeout=None: SimpleNamespace(returncode=1, stdout="", stderr="denied"))
    assert "denied" in sa._ensure_image("img:1", ctx, "x")

    def slow(args, timeout=None):
        raise subprocess.TimeoutExpired("docker", 1)

    monkeypatch.setattr(docker, "run", slow)
    assert sa._ensure_image("img:1", ctx, "x") == "Download took too long"
