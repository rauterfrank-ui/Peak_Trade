"""Explicit Shadow 4 abort readback. Only this slot may be released."""

from . import shadow_abort as protocol

FINAL = protocol._FINALS[4]


def resolve(queue, run, approval, *, confirm=None):
    return protocol.resolve(queue, run, approval, slot=4, confirm=confirm)


if __name__ == "__main__":
    protocol.main(4)
