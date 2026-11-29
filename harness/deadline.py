"""Use a monotonic deadline for local waits and external calls."""

import time


def bounded_timeout(limit, deadline):
    if deadline is None:
        return limit
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("Contest deadline reached")
    return min(limit, remaining)
