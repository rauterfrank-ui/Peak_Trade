"""One writer and an ordered readback journal for the isolated FLAT rehearsal.

All effects are local immutable files. A fresh process replays the original
decisions into disposable accounts. Only the next publication can lack an
acknowledgement. No replay of an external order is supported.
"""

from contextlib import contextmanager
import fcntl

from scripts.ops.offline_flat_originals_v1 import checked, digest, require, retain, study, workspace

JOURNAL = "adoption-journal.v1"


@contextmanager
def exclusive(root):
    """Lock the existing study even before either output directory exists."""
    workspace(root)
    path = root / "plan.json"
    require(path.is_file() and not path.is_symlink(), "PLAN")
    with path.open("rb") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("OFFLINE_FLAT_BUSY") from exc
        yield


def _files(folder):
    files = {}
    for path in folder.rglob("*"):
        require(not path.is_symlink() and (path.is_dir() or path.is_file()), "INVENTORY")
        if path.is_file():
            files[str(path.relative_to(folder))] = path
    return files


class Journal:
    def __init__(self, folder, bound):
        self.folder = folder
        self.log = folder.parent / JOURNAL
        require(folder.resolve() == folder and self.log.resolve() == self.log, "ROOT")
        if self.log.exists():
            workspace(self.log)
            require(folder.is_dir(), "SERIES_MISSING")
        else:
            require(not folder.exists() or not any(folder.iterdir()), "JOURNAL_MISSING")
            folder.mkdir(mode=0o700, exist_ok=True)
            workspace(folder)
            self.log.mkdir(mode=0o700)
        workspace(folder)
        self.generation = digest(bound)
        self.head = self.generation
        self.index = 0
        self.known = _files(folder)
        entries = _files(self.log)
        if not entries:
            require(not self.known, "GENERATION_MISSING")
            retain(self.log / "generation.json", bound)
        checked(self.log / "generation.json", self.generation)
        # A single prepared publication can be waiting for its file or its
        # acknowledgement. Reject all other gaps before extending the chain.
        entries.pop("generation.json", None)
        self.count, self.pending = divmod(len(entries), 2)
        parent = self.head
        for i in range(self.count + self.pending):
            prepared = study.read_v1(self.log / f"{i}.prepare")
            name = prepared["path"]
            require(
                prepared["sequence"] == i
                and prepared["generation"] == self.generation
                and prepared["previous"] == parent,
                "CHAIN",
            )
            if i < self.count or name in self.known:
                if name not in self.known:
                    raise FileNotFoundError("OFFLINE_FLAT_CONFIRMED_FILE_MISSING")
                checked(self.known.pop(name), prepared["pin"])
            if i < self.count:
                parent = digest(self._ack(prepared))
                checked(self.log / f"{i}.ack", parent)
        require(not self.known, "UNCERTAIN")

    @staticmethod
    def _ack(entry):
        return dict(prepared=digest(entry), confirmed=entry["pin"], authority="NONE")

    def owner(self, path, actual):
        # The first owner assigns per-process IDs. Recover those exact IDs even
        # if the writer died between preparation and publication. The caller
        # rechecks all economic terms against its fresh decision before writing.
        if self.index < self.count + self.pending:
            entry = study.read_v1(self.log / f"{self.index}.prepare")
            require(
                entry["path"] == str(path.relative_to(self.folder))
                and digest(entry.get("owner")) == entry["pin"],
                "OWNER",
            )
            return entry["owner"]
        return actual

    def publish(self, path, value):
        name = str(path.relative_to(self.folder))
        pin = digest(value)
        entry = dict(
            generation=self.generation,
            sequence=self.index,
            previous=self.head,
            path=name,
            pin=pin,
            authority="NONE",
        )
        if path.suffix == ".owner":
            entry["owner"] = value
        prepare = self.log / f"{self.index}.prepare"
        ack = self.log / f"{self.index}.ack"
        if self.index < self.count + self.pending:
            checked(prepare, digest(entry))
        else:
            require(not path.exists(), "UNEXPECTED_FILE")
            retain(prepare, entry)
        if self.index < self.count:
            checked(path, pin)
            checked(ack, digest(self._ack(entry)))
        else:
            retain(path, value)
            retain(ack, self._ack(entry))
        self.head = digest(self._ack(entry))
        self.index += 1
        return pin

    def finish(self):
        require(self.index >= self.count + self.pending, "TAIL")
