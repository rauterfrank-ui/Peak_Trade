/* macOS: provision empty register directories only. No account or service changes.
 * Build and review separately. Never install setuid or run from a writable checkout.
 */
#include <errno.h>
#include <fcntl.h>
#include <pwd.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/acl.h>
#include <sys/stat.h>
#include <unistd.h>

static void require_ok(int ok, const char *reason) {
    if (!ok) {
        fprintf(stderr, "%s\n", reason);
        exit(EXIT_FAILURE);
    }
}

static int directory(int parent, const char *name, uid_t owner, mode_t mode) {
    int fd = openat(parent, name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW_ANY | O_CLOEXEC);
    struct stat st;
    require_ok(fd >= 0 && fstat(fd, &st) == 0 && st.st_uid == owner &&
               (st.st_mode & 07777) == mode, "CUSTODY_DIRECTORY");
    errno = 0;
    acl_t acl = acl_get_fd_np(fd, ACL_TYPE_EXTENDED);
    if (acl) {
        acl_entry_t entry;
        require_ok(acl_get_entry(acl, ACL_FIRST_ENTRY, &entry) == -1 && errno == EINVAL,
                   "CUSTODY_ACL");
        acl_free(acl);
    } else {
        require_ok(errno == ENOENT, "CUSTODY_ACL_UNKNOWN");
    }
    return fd;
}

static int container(int parent, const char *name) {
    require_ok(mkdirat(parent, name, 0711) == 0 || errno == EEXIST, "CUSTODY_CONTAINER");
    return directory(parent, name, getuid(), 0711);
}

static void stage(int base, const char *cycle, uid_t service) {
    require_ok(strlen(cycle) == 64 && strspn(cycle, "0123456789abcdef") == 64,
               "CUSTODY_CYCLE");
    umask(0);
    int app = container(base, "PeakTrade");
    int store = container(app, "custody-v1");
    /* An interrupted allocation stays closed. Never chown or reuse a previous cycle. */
    require_ok(mkdirat(store, cycle, 0700) == 0, "CUSTODY_ALREADY_ASSIGNED_OR_FAILED");
    int root = directory(store, cycle, getuid(), 0700);
    const char *names[] = {"primary", "recovery", "issuance"};
    for (size_t i = 0; i < 3; ++i) {
        require_ok(mkdirat(root, names[i], 0700) == 0, "CUSTODY_NEW");
        int fd = directory(root, names[i], getuid(), 0700);
        require_ok(fchown(fd, service, (gid_t)-1) == 0, "CUSTODY_OWNER");
        close(fd);
        close(directory(root, names[i], service, 0700));
    }
    require_ok(fchmod(root, 0711) == 0, "CUSTODY_ACCESS");
    close(root);
    close(store);
    close(app);
    puts("EMPTY_LAYOUT_ONLY");
}

int main(int argc, char **argv) {
    require_ok(getuid() == geteuid() && getgid() == getegid(), "CUSTODY_PROCESS");
    int base = open("/Library/Application Support", O_RDONLY | O_DIRECTORY |
                   O_NOFOLLOW_ANY | O_CLOEXEC);
    struct stat st;
    require_ok(base >= 0 && fstat(base, &st) == 0 && st.st_uid == 0 &&
               !(st.st_mode & 0022), "CUSTODY_PARENT");
    if (argc == 2 && !strcmp(argv[1], "--inspect")) {
        if (fstatat(base, "PeakTrade", &st, AT_SYMLINK_NOFOLLOW) == -1) {
            require_ok(errno == ENOENT, "CUSTODY_INSPECTION");
            puts("LAYOUT_MISSING");
        } else {
            int app = directory(base, "PeakTrade", 0, 0711);
            if (fstatat(app, "custody-v1", &st, AT_SYMLINK_NOFOLLOW) == -1) {
                require_ok(errno == ENOENT, "CUSTODY_INSPECTION");
                puts("LAYOUT_MISSING");
            } else {
                close(directory(app, "custody-v1", 0, 0711));
                puts("CONTAINER_ONLY");
            }
            close(app);
        }
    } else {
        require_ok(argc == 5 && !strcmp(argv[1], "--stage-empty") && getuid() == 0,
                   "CUSTODY_ADMIN_REQUIRED");
        /* The provisioning owner supplies both a dedicated account name and its pinned UID. */
        const struct passwd *pw = getpwnam(argv[3]);
        require_ok(pw && pw->pw_uid > 0 && !strcmp(pw->pw_name, argv[3]) &&
                   (!strcmp(pw->pw_shell, "/usr/bin/false") ||
                    !strcmp(pw->pw_shell, "/usr/sbin/nologin")), "CUSTODY_SERVICE_ACCOUNT");
        char uid[32];
        snprintf(uid, sizeof uid, "%u", (unsigned)pw->pw_uid);
        require_ok(!strcmp(uid, argv[4]), "CUSTODY_SERVICE_UID");
        stage(base, argv[2], pw->pw_uid);
    }
    close(base);
    return 0;
}
