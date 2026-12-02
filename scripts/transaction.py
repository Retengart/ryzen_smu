import errno
import fcntl
import os
import struct

_PACKET = struct.Struct("=9I")
# Linux x86 _IOWR(0xb7, 0, struct ryzen_smu_transaction).
_REQUEST = 0xC024B700


def transact(kind, selector, args):
    """Return six output words, or None if only the legacy sysfs ABI exists."""
    data = bytearray(_PACKET.pack(kind, selector, 0, *args))
    try:
        fd = os.open("/dev/ryzen_smu", os.O_RDWR | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    try:
        try:
            fcntl.ioctl(fd, _REQUEST, data)
        except OSError as error:
            if error.errno == errno.ENOTTY:
                return None
            raise
    finally:
        os.close(fd)
    _, _, status, *result = _PACKET.unpack(data)
    if status != 1:
        raise OSError(errno.EIO, f"SMU transaction failed with status 0x{status:02x}")
    return result
