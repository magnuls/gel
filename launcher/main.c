#include <CoreFoundation/CoreFoundation.h>
#include <Python.h>
#include <Security/Security.h>
#include <dlfcn.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern char **environ;

static int fail(CFStringRef reason) {
    CFShow(reason);
    CFUserNotificationDisplayNotice(0, kCFUserNotificationStopAlertLevel, NULL, NULL, NULL, CFSTR("Webcam Control did not open"), reason, NULL);
    return 1;
}

static int unchanged(void) {
    SecCodeRef self = NULL;
    SecStaticCodeRef files = NULL;
    int good = !SecCodeCopySelf(kSecCSDefaultFlags, &self)
        && !SecCodeCopyStaticCode(self, kSecCSDefaultFlags, &files)
        && !SecStaticCodeCheckValidity(files, kSecCSDefaultFlags, NULL);
    if (self) CFRelease(self);
    if (files) CFRelease(files);
    return good;
}

static void clean_environment(void) {
    static const char *names[] = {"HOME", "USER", "LOGNAME", "SHELL", "TMPDIR", "LANG", "LC_ALL", "__CF_USER_TEXT_ENCODING"};
    enum { COUNT = sizeof names / sizeof *names };
    static char *kept[COUNT + 2];
    int n = 0;
    for (int i = 0; i < COUNT; i++) {
        const char *value = getenv(names[i]);
        if (value) asprintf(&kept[n++], "%s=%s", names[i], value);
    }
    kept[n] = "PATH=/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin";
    environ = kept;
}

int main(int argc, char **argv) {
    if (!unchanged()) return fail(CFSTR("Its files were changed after it was built. Run launcher/build.sh to build it again."));
    clean_environment();

    char found[PATH_MAX], root[PATH_MAX], path[PATH_MAX + 64];
    uint32_t size = sizeof found;
    if (_NSGetExecutablePath(found, &size) || !realpath(found, root)) return 1;
    for (int i = 0; i < 2; i++) *strrchr(root, '/') = 0;
    strlcat(root, "/Resources", sizeof root);

    snprintf(path, sizeof path, "%s/python/Python", root);
    void *library = dlopen(path, RTLD_NOW | RTLD_GLOBAL);
    if (!library) {
        fprintf(stderr, "%s\n", dlerror());
        return fail(CFSTR("Python did not load. Run launcher/build.sh to build it again."));
    }
#define USE(name) __typeof__(name) *f_##name = dlsym(library, #name)
    USE(PyConfig_InitIsolatedConfig);
    USE(PyConfig_SetBytesString);
    USE(PyConfig_SetBytesArgv);
    USE(PyWideStringList_Append);
    USE(Py_DecodeLocale);
    USE(Py_InitializeFromConfig);
    USE(PyStatus_Exception);
    USE(Py_ExitStatusException);
    USE(Py_RunMain);

    PyConfig config;
    f_PyConfig_InitIsolatedConfig(&config);
    config.write_bytecode = 0;
    config.site_import = 0;
    config.install_signal_handlers = 1;
    config.module_search_paths_set = 1;
    static const char *folders[] = {"app", "python/lib/python3.14", "python/lib/python3.14/lib-dynload", "packages"};
    for (int i = 0; i < 4; i++) {
        snprintf(path, sizeof path, "%s/%s", root, folders[i]);
        f_PyWideStringList_Append(&config.module_search_paths, f_Py_DecodeLocale(path, NULL));
    }
    snprintf(path, sizeof path, "%s/python", root);
    f_PyConfig_SetBytesString(&config, &config.home, path);
    f_PyConfig_SetBytesString(&config, &config.run_module, "webcam_gui");
    f_PyConfig_SetBytesArgv(&config, argc, argv);
    PyStatus status = f_Py_InitializeFromConfig(&config);
    if (f_PyStatus_Exception(status)) f_Py_ExitStatusException(status);
    return f_Py_RunMain();
}
