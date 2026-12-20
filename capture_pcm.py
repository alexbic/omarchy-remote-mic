"""Capture a complete one-second test window, not a fixed process lifetime."""
import os
import select
import subprocess
import time


def collect(process, label, timeout=5.0):
    start = time.monotonic()
    deadline = start + timeout
    first = None
    data = bytearray()
    try:
        while len(data) < 96000:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([process.stdout], [], [], remaining)[0]:
                break
            block = os.read(process.stdout.fileno(), min(16384, 96000 - len(data)))
            if not block:
                break
            if first is None:
                # A slow graph connection must not consume the sampling window.
                now = time.monotonic()
                first = round(now - start, 4)
                deadline = now + timeout
            data.extend(block)
        elapsed = time.monotonic() - start
    finally:
        process.terminate()
        try:
            _, error = process.communicate(timeout=1.5)
        except subprocess.TimeoutExpired:
            process.kill()
            _, error = process.communicate()
    if len(data) != 96000:
        raise AssertionError(f'{label}: {len(data)}/96000 bytes; first={first}; '
                             f'elapsed={elapsed:.3f}; stderr={(error or b"")[:90]!r}')
    return data, first
