/* SPDX-License-Identifier: GPL-2.0 WITH Linux-syscall-note */
#ifndef RYZEN_SMU_IOCTL_H
#define RYZEN_SMU_IOCTL_H

#include <linux/ioctl.h>
#include <linux/types.h>

enum ryzen_smu_transaction_kind {
    RYZEN_SMU_RSMU = 0,
    RYZEN_SMU_MP1 = 1,
    RYZEN_SMU_HSMP = 2,
    RYZEN_SMU_SMN_READ = 3,
    RYZEN_SMU_SMN_WRITE = 4,
};

struct ryzen_smu_transaction {
    __u32 kind;
    __u32 selector; /* mailbox opcode or SMN address */
    __u32 status;   /* output: SMU return value */
    __u32 args[6];  /* SMN uses args[0] */
};

#define RYZEN_SMU_TRANSACTION _IOWR(0xb7, 0, struct ryzen_smu_transaction)
#endif
