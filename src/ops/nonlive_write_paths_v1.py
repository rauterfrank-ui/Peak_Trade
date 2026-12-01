"""Read N1's persistent deployment bindings before a test starter opens a writer.

An installed launch agent and a parked copy under ~/.config/peak_trade may
coexist. Both reserve their paths even when the service or its state is absent.
"""

import json
import os
from pathlib import Path
import plistlib
import pwd
import stat
import sys


_LABEL = "de.peaktrade.n1-host.v2"
_REQUIRED = {
    "lane_state_root",
    "private_store_root",
    "lock_root",
    "occupied_mark_proof_root",
    "public_store_root",
    "cap24_productivity_root",
    "f1_m9_ledger_root",
}


def _account_home():
    return Path(pwd.getpwuid(os.getuid()).pw_dir)


def _canonical(value):
    path = Path(value)
    if not path.is_absolute() or path != path.resolve():
        raise ValueError("N1_TEST_CANONICAL_PATH_REQUIRED")
    return path


def _unique(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("N1_LIVE_MANIFEST_DUPLICATE_FIELD")
        result[name] = value
    return result


def _parked_roots(home, reservation):
    try:
        info = reservation.lstat()
    except FileNotFoundError:
        return set()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o022
        or info.st_nlink != 1
    ):
        raise ValueError("N1_PARKED_PATH_RESERVATION_INVALID")
    record = json.loads(_canonical(reservation).read_bytes(), object_pairs_hook=_unique)
    if (
        not isinstance(record, dict)
        or set(record) != {"schema", "checkout", "deployment_root"}
        or record["schema"] != "n1.nonlive_path_reservation.v1"
    ):
        raise ValueError("N1_PARKED_PATH_RESERVATION_INVALID")
    checkout = _canonical(record["checkout"])
    deployment = _canonical(record["deployment_root"])
    if (
        checkout != home / ".local/share/peak_trade/n1-live-checkout"
        or deployment.parent != home / ".local/state/peak_trade/deployments"
        or not checkout.is_dir()
        or not deployment.is_dir()
    ):
        raise ValueError("N1_PARKED_PATH_RESERVATION_INVALID")
    return {checkout, deployment}


def _reserved_paths():
    home = _account_home()
    descriptors = [
        home / folder / (_LABEL + ".plist")
        for folder in ("Library/LaunchAgents", ".config/peak_trade")
    ]
    reservation = home / ".config/peak_trade/n1-live-path-reservation-v1.json"
    parked = _parked_roots(home, reservation)
    reserved = {*descriptors, reservation, *parked}
    found = bool(parked)
    for descriptor in descriptors:
        try:
            descriptor.lstat()
        except FileNotFoundError:
            continue
        agent = plistlib.loads(_canonical(descriptor).read_bytes())
        args = agent["ProgramArguments"]
        if (
            agent["Label"] != _LABEL
            or len(args) != 6
            or args[1:5] != ["-m", "src.ops.n1_mac_host_service_v2", "run", "--manifest"]
        ):
            raise ValueError("N1_LIVE_SERVICE_BINDING_INVALID")
        manifest = _canonical(args[-1])
        record = json.loads(manifest.read_bytes(), object_pairs_hook=_unique)
        roots = record["runtime_request_config"]["roots"]
        if record["schema"] != "n1_unattended_host_service.v2" or not _REQUIRED.issubset(roots):
            raise ValueError("N1_LIVE_MANIFEST_ROOTS_REQUIRED")
        checkout = _canonical(record["repository_root"])
        gate = record["filegate"]
        environment = agent["EnvironmentVariables"]
        if (
            checkout != _canonical(agent["WorkingDirectory"])
            or Path(args[0]) != checkout / "scripts/pt"
            or environment.get("PEAK_KILL_SWITCH_STATE_PATH") != gate["path"]
            or environment.get("PEAK_FILEGATE_AUTHORITY_ROOT") != gate.get("authority_root")
        ):
            raise ValueError("N1_LIVE_SERVICE_MANIFEST_MISMATCH")
        reserved.update(
            (checkout, _canonical(record["state_root"]), manifest, _canonical(gate["path"]).parent)
        )
        reserved.update(_canonical(path) for path in roots.values())
        if "authority_root" in gate:
            reserved.add(_canonical(gate["authority_root"]))
        found = True
    if not found:
        raise ValueError("N1_LIVE_PATH_RESERVATION_MISSING")
    return reserved


def _comparison_path(path):
    # Case-insensitive APFS can alias even a not-yet-created child at restart.
    if sys.platform == "darwin":
        import unicodedata

        return Path(unicodedata.normalize("NFD", str(path)).casefold())
    return path


def _reject_redirects(path):
    if path.is_symlink() or (path.is_file() and path.stat().st_nlink > 1):
        raise ValueError("N1_TEST_WRITE_ALIAS:" + str(path))


def _raise_walk_error(error):
    raise error


def require_nonlive_write_paths_v1(*targets):
    paths = [_canonical(target) for target in targets if target is not None]
    if not paths:
        return
    timing = os.environ.get("PEAK_TRADE_NONLIVE_TIMING_DIR")
    if timing:
        paths.append(_canonical(timing))
    protected = [_comparison_path(path) for path in _reserved_paths()]
    for path in paths:
        key = _comparison_path(path)
        if any(key.is_relative_to(root) or root.is_relative_to(key) for root in protected):
            raise ValueError("N1_LIVE_WRITE_PATH_OVERLAP:" + str(path))
        _reject_redirects(path)
        if path.is_dir():
            for parent, dirs, files in os.walk(path, onerror=_raise_walk_error):
                for name in (*dirs, *files):
                    _reject_redirects(Path(parent) / name)


def paper_write_paths_v1(root, *, opening):
    root = Path(root)
    return (root, root.with_name(root.name + "-inputs")) if opening else (root,)


def shadow_write_paths_v1(evidence, fingerprint, artifact, *, session=None):
    siblings = []
    if session is not None:
        if not session or Path(session).name != session or session in {".", ".."}:
            raise ValueError("N1_TEST_SESSION_PATH_REQUIRED")
        for folder in (
            "instrument-card-stream",
            "instrument-card-captures",
            "swap-public-facts",
            "entry-reconciliation",
        ):
            siblings.append(Path(evidence).parent / folder / session)
    dashboard = None
    if os.environ.get("PEAK_TRADE_O7_LIVE_OHLCV_BRIDGE_ENABLED") == "1":
        dashboard = Path(os.environ["PEAK_TRADE_STATE_ROOT"]).expanduser()
    temporary = None if artifact is None else Path(str(artifact) + ".tmp")
    return evidence, fingerprint, artifact, temporary, dashboard, *siblings
