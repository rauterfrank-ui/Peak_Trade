"""Explicit Shadow 1 abort readback. Only this slot may be released."""

from . import shadow_abort as protocol

FINAL = protocol._FINALS[1]


def resolve(queue, run, approval, *, confirm=None):
    return protocol.resolve(queue, run, approval, slot=1, confirm=confirm)


if __name__ == "__main__":
    protocol.main(1)
