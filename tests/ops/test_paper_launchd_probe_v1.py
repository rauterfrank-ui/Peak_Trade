"""Portable checks of the opt-in probe. Never contact launchd in pytest."""

import plistlib
from types import SimpleNamespace as NS

import pytest

from tests.ops import paper_launchd_probe_v1 as probe


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    parent = tmp_path.resolve()
    monkeypatch.setattr(probe, "PARENT", parent)
    monkeypatch.setattr(probe, "_control", lambda *a: pytest.fail("native call"))
    base = parent / ("deadline-" + "a" * 32 + "-private")
    base.mkdir(mode=0o700)
    original = probe.svc.LABEL
    p = probe.sandbox.make_job(base, monkeypatch)
    probe._bind(monkeypatch, base)
    path = p.root / "service.plist"
    raw = probe.svc.template(p.root, p.schedule)
    current = plistlib.loads(raw)
    assert original != current["Label"] == probe._identity(base)
    assert current["ProgramArguments"][3] == probe.MODULE
    current["ProgramArguments"][3] = p.spec["ProgramArguments"][3]
    current["Label"] = original
    assert current == p.spec
    probe.ctl.save(path, raw)
    return p


def test_native_boundary(isolated):
    p = isolated
    probe.sandbox.activate_double(p)
    probe.svc._pause()
    probe.svc._halt()
    probe.svc._idle()
    assert len(p.launch.actions) == 12
    assert not (p.root / "service-claim.json").exists()


@pytest.mark.parametrize("change", ["private", "module", "label", "args", "restart", "directory"])
def test_reject_foreign_job(isolated, change):
    p = isolated
    path = p.root / "service.plist"
    spec = plistlib.loads(path.read_bytes())
    if change == "module":
        spec["ProgramArguments"][3] = p.spec["ProgramArguments"][3]
    if change == "label":
        spec["Label"] = p.spec["Label"]
    if change == "args":
        spec["ProgramArguments"][4] = str(p.base)
    if change == "restart":
        spec["KeepAlive"] = True
    if change == "directory":
        spec["WorkingDirectory"] = str(p.base)
    probe.ctl.save(path, plistlib.dumps(spec))
    if change == "private":
        p.base.chmod(0o755)
    with pytest.raises(ValueError), probe._managed(p):
        pytest.fail("unvalidated launch")


def test_cleanup_after_driver_failure(isolated, monkeypatch):
    p = isolated
    path = p.root / "service.plist"
    (p.base / "case").write_text("clean")
    calls = []
    target = probe.ctl.domain + "/" + probe._identity(p.base)

    def control(action, *args):
        calls.append((action, args))
        return NS(check_returncode=lambda: None)

    answers = iter([None, f"job = {{\n\tpath = {path}\n}}", None])
    monkeypatch.setattr(probe, "_print", lambda base: next(answers))
    monkeypatch.setattr(probe, "_control", control)
    monkeypatch.setattr(probe.subprocess, "run", lambda *a, **kw: None)
    with pytest.raises(RuntimeError, match="driver"), probe._managed(p):
        raise RuntimeError("driver")
    assert calls == [("bootstrap", (probe.ctl.domain, str(path))), ("bootout", (target,))]


@pytest.mark.parametrize("case", ["claim", "heartbeat"])
def test_marker_set_matches_crash_phase(isolated, case):
    p = isolated
    if case == "heartbeat":
        probe.sandbox.activate_double(p)
        probe.svc._pause()
        probe.svc._halt()
    probe.sandbox.h.archive(p.trust, confirmation=p.gen)
    probe._archive(p, case)
    with pytest.raises(ValueError, match="MARKER_SET"):
        probe._archive(p, "heartbeat" if case == "claim" else "claim")
    probe.ctl.save(p.folder / "shutdown/unexpected", b"unexpected")
    with pytest.raises(ValueError, match="MARKER_SET"):
        probe._archive(p, case)
