#include <assert.h>
#include <errno.h>
#include <string.h>
#include <sys/types.h>

typedef long long loff_t;
struct kernfs_open_file { void *priv; };
struct seq_file { void *private; };
struct file { void *private_data; };
struct kobject { int unused; };
struct bin_attribute { int unused; };
#define BIN_ATTR_CONST const
#define PM_TABLE_MAX_SIZE 8192
#define HZ 1000
#define time_after_eq(a, b) ((a) >= (b))
#define SMU_Return_OK 1
#define DEFINE_MUTEX(name) int name
static unsigned long jiffies = 10;
#define mutex_lock(p) ((void)(p))
#define mutex_unlock(p) ((void)(p))

static unsigned char pm_table[PM_TABLE_MAX_SIZE];
static struct {
    void *device;
    unsigned char *pm_table;
    size_t pm_table_read_size;
} g_driver = { NULL, pm_table, PM_TABLE_MAX_SIZE };
static int generation;

static int smu_read_pm_table(void *device, unsigned char *buf, size_t *len) {
    (void)device;
    memset(buf, 'A' + generation++, *len);
    return SMU_Return_OK;
}

/* The production read callback and its state are extracted by test_userspace.py. */
#include "pm_table_callback.inc"

int main(void) {
    struct kernfs_open_file first_state = { 0 }, suffix_state = { 0 }, next_state = { 0 };
    struct seq_file first_seq = { &first_state }, suffix_seq = { &suffix_state }, next_seq = { &next_state };
    struct file first = { &first_seq }, suffix = { &suffix_seq }, next = { &next_seq };
    char prefix[4096], tail[4096], tmp[4096];

    /* A suffix-only reader must not finish the first reader's pass. */
    assert(pm_table_read(&first, NULL, NULL, prefix, 0, sizeof prefix) == 4096);
    assert(pm_table_read(&suffix, NULL, NULL, tmp, 4096, sizeof tmp) == 4096);
    assert(pm_table_read(&next, NULL, NULL, tmp, 0, sizeof tmp) == 4096);
    assert(pm_table_read(&first, NULL, NULL, tail, 4096, sizeof tail) == 4096);
    assert(prefix[0] == tail[0]);

    /* After another reader refreshes, the old reader must restart. */
    jiffies += HZ;
    assert(pm_table_read(&first, NULL, NULL, prefix, 0, sizeof prefix) == 4096);
    jiffies += HZ;
    assert(pm_table_read(&next, NULL, NULL, tmp, 0, sizeof tmp) == 4096);
    assert(tmp[0] != prefix[0]);
    assert(pm_table_read(&first, NULL, NULL, tail, 4096, sizeof tail) == -EAGAIN);
    assert(pm_table_read(&first, NULL, NULL, tail, 4096, sizeof tail) == -EAGAIN);
    assert(pm_table_read(&first, NULL, NULL, prefix, 0, sizeof prefix) == 4096);
    assert(pm_table_read(&first, NULL, NULL, tail, 4096, sizeof tail) == 4096);
    assert(prefix[0] == tail[0]);

    /* A complete single-read pass leaves no pending reader. */
    assert(pm_table_read(&next, NULL, NULL, tail, 4096, sizeof tail) == 4096);
    g_driver.pm_table_read_size = sizeof prefix;
    assert(pm_table_read(&first, NULL, NULL, prefix, 0, sizeof prefix) == 4096);
    assert(pm_table_read(&next, NULL, NULL, tmp, 0, sizeof tmp) == 4096);
    assert(prefix[0] != tmp[0]);
}
