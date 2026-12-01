#!/bin/python

import os
import sys
import struct
from pathlib import Path
from transaction import transact
from processor import firmware_version, read_codename

FS_PATH = "/sys/kernel/ryzen_smu_drv/"

VER_PATH = FS_PATH + "version"
SMN_PATH = FS_PATH + "smn"
SMU_ARGS = FS_PATH + "smu_args"
RSMU_CMD = FS_PATH + "rsmu_cmd"
CN_PATH = FS_PATH + "codename"
PM_PATH = FS_PATH + "pm_table"


def is_root():
    return os.getenv("SUDO_USER") is not None or os.geteuid() == 0


def driver_loaded():
    return os.path.isfile(VER_PATH)


def pm_table_supported():
    return os.path.isfile(PM_PATH)


def read_file32(file):
    with open(file, "rb") as fp:
        result = fp.read(4)
        result = struct.unpack("<I", result)[0]
        fp.close()

    return result


def write_file32(file, value):
    with open(file, "wb") as fp:
        result = fp.write(struct.pack("<I", value))
        fp.close()

    return result == 4


def write_file64(file, value1, value2):
    with open(file, "wb") as fp:
        result = fp.write(struct.pack("<II", value1, value2))
        fp.close()

    return result == 8


def read_file192(file):
    with open(file, "rb") as fp:
        result = fp.read(24)
        result = struct.unpack("<IIIIII", result)
        fp.close()

    return result


def write_file192(file, v1, v2, v3, v4, v5, v6):
    with open(file, "wb") as fp:
        result = fp.write(struct.pack("<IIIIII", v1, v2, v3, v4, v5, v6))
        fp.close()

    return result == 24


def read_smn_addr(addr):
    result = transact(3, addr, [0] * 6)
    if result is not None:
        return result[0]
    if write_file32(SMN_PATH, addr) == False:
        print("Failed to read SMN address: {:08X}".format(addr))
        return 0

    value = read_file32(SMN_PATH)

    if value == False:
        return 0

    return value


def write_smn_addr(addr, value):
    if transact(4, addr, [value, 0, 0, 0, 0, 0]) is not None:
        return True
    if write_file64(SMN_PATH, addr, value) == False:
        print(
            "Failed to write SMN address {:08X} with value: {:08X}".format(addr, value)
        )
        return False

    return read_file32(SMN_PATH) == 1


def smu_command(op, arg1, arg2=0, arg3=0, arg4=0, arg5=0, arg6=0):
    args = transact(0, op, [arg1, arg2, arg3, arg4, arg5, arg6])
    if args is not None:
        return args
    if not write_file192(SMU_ARGS, arg1, arg2, arg3, arg4, arg5, arg6):
        return False
    if not write_file32(RSMU_CMD, op):
        return False
    # sysfs store returns after the mailbox request completes.
    value = read_file32(RSMU_CMD)
    if value != 1:
        print(f"SMU Command Result Failed: 0x{value:02x}")
        return False

    args = read_file192(SMU_ARGS)

    if args == False:
        print("Failed to read SMU response arguments")
        return False

    return args


def test_get_version():
    args = smu_command(0x02, 1)

    if args == False:
        return False

    v_test = firmware_version(args[0])
    if v_test == Path(VER_PATH).read_text().strip():
        print(f"Retrieved SMU Version: v{v_test}")
        return True

    print("SMU Test: Failed!")
    return False


def test_get_codename():
    print("Processor Code Name: " + read_codename(CN_PATH))
    return True


def main():
    if is_root() == False:
        print("Script must be run with root privileges.")
        return

    if driver_loaded() == False:
        print("The driver doesn't seem to be loaded.")
        return

    if test_get_version() == False:
        return

    if test_get_codename() == False:
        return

    if pm_table_supported():
        print("PM Table: Supported")
    else:
        print("PM Table: Unsupported")

    val = read_smn_addr(0x50200)

    if val != False:
        print("SMN Offset[0x50200]: 0x{:08x}\n".format(val))
        print("Everything seems to be working properly!")
        return True
    else:
        print("Failed to read SMN address. Is your system supported?")


if __name__ == "__main__":
    try:
        sys.exit(0 if main() else 1)
    except (OSError, ValueError, struct.error) as error:
        sys.exit(str(error))
