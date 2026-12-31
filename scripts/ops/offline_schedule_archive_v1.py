"""One private in-process 08c prefix. Never a replacement for cold verification."""

import os
import stat

from src.learning import stunde_null_schedule_v1 as s

VERSION = "s4.schedule.archive.v2"
check = s._check


def compact(plan):
    check("archive" not in plan or plan["archive"] == VERSION, "BOOT_ARCHIVE")
    return "archive" in plan


def receipt(series, claim, row):
    """Keep the freeze exactly once. Bind the full reproducible output by digest."""
    parent = s.dg(claim)
    if not compact(series.plan):
        return dict(claim=parent, row=row, fit=series.fit, result=series.result)
    frozen = row["stage"] == "train" and "derived_ns" in row
    return dict(
        claim=parent,
        row=row,
        fit=series.fit if frozen else None,
        fit_pin=series.fit_pin,
        result_pin=s.dg(series.result) if series.result is not None else None,
    )


def _stamp(path, directory=False):
    st = os.lstat(path)
    check(
        stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode) and st.st_nlink == 1,
        "BOOT_FILE",
    )
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_mode)


class Prefix:
    """Track only file identities between custody callbacks. Never cache across runs."""

    def __init__(self, root):
        self.root = root
        self.base = _stamp(root, True)
        self.files = []

    def read(self, path):
        before = _stamp(path)
        data = s.read_v1(path)
        check(_stamp(path) == before, "BOOT_CHANGED")
        self.files.append((str(path), before, False))
        return data

    def folder(self, path):
        before = _stamp(path, True)
        check(set(os.listdir(path)) == {"claim.json", "receipt.json"}, "BOOT_INTERRUPTED")
        self.files.append((str(path), before, True))

    def verify(self):
        check(
            _stamp(self.root, True) == self.base and self.root.resolve() == self.root,
            "BOOT_CHANGED",
        )
        for path, signature, directory in self.files:
            check(_stamp(path, directory) == signature, "BOOT_CHANGED")

    def confirm(self, path, claim, item):
        """Only the new pair gets a content read. Check the exact bytes' semantic digests."""
        current = _stamp(self.root, True)
        check(
            current[:2] == self.base[:2] and len(os.listdir(self.root)) == claim["index"] + 2,
            "BOOT_CHANGED",
        )
        self.base = current
        self.folder(path)
        check(s.dg(self.read(path / "claim.json")) == s.dg(claim), "BOOT_CHAIN")
        head = s.dg(item)
        check(s.dg(self.read(path / "receipt.json")) == head, "BOOT_REPLAY")
        self.verify()
        return head
