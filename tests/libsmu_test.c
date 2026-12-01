#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <unistd.h>
#include "libsmu.h"

static int pm_fd = -1;
static unsigned int stale_reads;

ssize_t __real_read(int fd, void *buf, size_t count);

ssize_t __wrap_read(int fd, void *buf, size_t count) {
    if (fd != pm_fd || stale_reads == 0)
        return __real_read(fd, buf, count);

    if (lseek(fd, 0, SEEK_CUR) == 0) {
        ssize_t n = __real_read(fd, buf, count / 2);
        assert(n > 0);
        memset(buf, 'A', n);
        return n;
    }

    stale_reads--;
    errno = EAGAIN;
    return -1;
}

static int open_descriptors(void) {
    int count = 0;
    for (int fd = 0; fd < 64; ++fd)
        count += fcntl(fd, F_GETFD) != -1;
    return count;
}

int main(int argc, char **argv) {
    assert(argc == 2);
    const char *test = argv[1];
    if (strcmp(test, "fd-zero") == 0)
        close(STDIN_FILENO);

    int before = open_descriptors();
    smu_obj_t object;
    smu_return_val result = smu_init(&object);
    if (strcmp(test, "incomplete") == 0)
        assert(result == SMU_Return_RWError);
    else if (strcmp(test, "unsupported") == 0)
        assert(result == SMU_Return_DriverVersion);
    else if (strcmp(test, "malformed") == 0)
        assert(result == SMU_Return_DriverVersion);
    else
        assert(result == SMU_Return_OK);

    if (strcmp(test, "fd-zero") == 0) {
        assert(object.fd_smn == STDIN_FILENO);
        assert(fcntl(object.fd_smn, F_GETFD) != -1);
    }

    if (strcmp(test, "pm-restart") == 0) {
        unsigned char table[8192];
        pm_fd = object.fd_pm_table;
        assert(pm_fd >= 0);

        stale_reads = 1;
        assert(smu_read_pm_table(&object, table, sizeof table) == SMU_Return_OK);
        for (size_t i = 0; i < sizeof table; ++i)
            assert(table[i] == 'B');

        stale_reads = 4;
        assert(smu_read_pm_table(&object, table, sizeof table) == SMU_Return_RWError);
        assert(stale_reads == 1);
    }

    smu_free(&object);
    assert(open_descriptors() == before);
    return 0;
}
