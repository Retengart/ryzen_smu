import os


def read_pm_snapshot(path):
    """Keep only complete PM snapshots, reopening after a stale chunk."""
    for attempt in range(3):
        try:
            with open(path, "rb", buffering=0) as file:
                # FileIO.readall() can return partial data when the kernel reports EAGAIN.
                snapshot = bytearray()
                while chunk := os.read(file.fileno(), 8192):
                    snapshot.extend(chunk)
                return bytes(snapshot)
        except BlockingIOError:
            if attempt == 2:
                raise
