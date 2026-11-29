#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

#define PYTHON "/Library/Frameworks/Python.framework/Versions/3.14/Python"

int main(int argc, char **argv) {
    char folder[1024], python[1100];
    snprintf(folder, sizeof folder, "%s/claude-projects/webcam-gui", getenv("HOME"));
    snprintf(python, sizeof python, "%s/.venv/bin/python", folder);
    if (chdir(folder) != 0) {
        perror(folder);
        return 1;
    }
    setenv("__PYVENV_LAUNCHER__", python, 1);
    void *library = dlopen(PYTHON, RTLD_NOW | RTLD_GLOBAL);
    int (*run)(int, char **) = library ? (int (*)(int, char **))dlsym(library, "Py_BytesMain") : NULL;
    if (!run) {
        fprintf(stderr, "%s\n", dlerror());
        return 1;
    }
    char **args = calloc(argc + 3, sizeof *args);
    args[0] = python;
    args[1] = "-m";
    args[2] = "webcam_gui";
    for (int i = 1; i < argc; i++) args[i + 2] = argv[i];
    return run(argc + 2, args);
}
