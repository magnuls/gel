#include <dlfcn.h>
#include <libavformat/avformat.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

extern char **environ;
int responsibility_spawnattrs_setdisclaim(posix_spawnattr_t *, int);

static int run(char **command) {
    posix_spawnattr_t options;
    posix_spawnattr_init(&options);
    posix_spawnattr_setflags(&options, POSIX_SPAWN_SETEXEC);
    int failed = responsibility_spawnattrs_setdisclaim(&options, 1);
    if (!failed) failed = posix_spawn(&(pid_t){0}, command[0], NULL, &options, command, environ);
    fprintf(stderr, "Could not start %s. %s\n", command[0], strerror(failed));
    return 1;
}

static int relay(int source) {
    char address[8192], reason[256];
    size_t length = 0;
    ssize_t got;
    while (length < sizeof address - 1 && (got = read(source, address + length, sizeof address - 1 - length)) > 0) length += got;
    address[length] = 0;
    close(source);
    void *library = dlopen("/opt/homebrew/lib/libavformat.dylib", RTLD_NOW);
    if (!library) {
        fprintf(stderr, "Streaming needs ffmpeg. Run: brew install ffmpeg\n");
        return 1;
    }
#define USE(name) __typeof__(name) *f_##name = dlsym(library, #name)
    USE(avformat_version);
    USE(avio_open);
    USE(avio_write);
    USE(avio_flush);
    USE(avio_closep);
    USE(av_log_set_level);
    USE(av_strerror);
    if (f_avformat_version() >> 16 != LIBAVFORMAT_VERSION_MAJOR) {
        fprintf(stderr, "ffmpeg was updated. Run ./launcher/build.sh again.\n");
        return 1;
    }
    f_av_log_set_level(AV_LOG_QUIET);
    AVIOContext *server = NULL;
    int error = f_avio_open(&server, address, AVIO_FLAG_WRITE);
    static unsigned char data[65536];
    while (error >= 0 && (got = read(0, data, sizeof data)) > 0) {
        f_avio_write(server, data, (int)got);
        f_avio_flush(server);
        error = server->error;
    }
    int closed = f_avio_closep(&server);
    if (error >= 0) error = closed;
    if (error >= 0) return 0;
    f_av_strerror(error, reason, sizeof reason);
    fprintf(stderr, "The server ended the connection. %s.\n", reason);
    return 1;
}

int main(int argc, char **argv) {
    if (argc > 2 && !strcmp(argv[1], "run")) return run(argv + 2);
    if (argc == 3 && !strcmp(argv[1], "relay")) return relay(atoi(argv[2]));
    return 2;
}
