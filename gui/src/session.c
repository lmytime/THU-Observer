#include <stdlib.h>
#include <unistd.h>

// Only this fixed entry point is launched through macOS administrator authorization.
// Start the frozen runtime with a clean environment before its bootloader runs.
int main(void) {
    const char path[] = "/Library/PrivilegedHelperTools/org.thu-observer.client/lco-engine";
    char *const arguments[] = {"lco-engine", "session", NULL};
    char *const environment[] = {"PATH=/usr/bin:/bin:/usr/sbin:/sbin", "HOME=/var/root",
                                 "LANG=en_US.UTF-8", "TMPDIR=/private/tmp", NULL};
    if (geteuid() != 0 || setuid(0) != 0 || chdir("/") != 0) return EXIT_FAILURE;
    execve(path, arguments, environment);
    return EXIT_FAILURE;
}
