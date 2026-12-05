/* Let the headless Habitat process enumerate the Mesa software device only.
 * Load this shim only for a CPU replay with the Mesa EGL vendor selected. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdlib.h>
#include <string.h>

#include <EGL/egl.h>
#include <EGL/eglext.h>

static PFNEGLGETPROCADDRESSPROC original_lookup;

static EGLBoolean EGLAPIENTRY software_devices(EGLint maximum, EGLDeviceEXT *devices, EGLint *total) {
    PFNEGLQUERYDEVICESEXTPROC list = (PFNEGLQUERYDEVICESEXTPROC) original_lookup("eglQueryDevicesEXT");
    PFNEGLQUERYDEVICESTRINGEXTPROC extensions =
        (PFNEGLQUERYDEVICESTRINGEXTPROC) original_lookup("eglQueryDeviceStringEXT");
    EGLint count = 0;
    if (!list || !extensions || !total || !list(0, NULL, &count) || count <= 0)
        return EGL_FALSE;

    EGLDeviceEXT *pool = calloc((size_t) count, sizeof(*pool));
    if (!pool) return EGL_FALSE;
    EGLBoolean available = list(count, pool, &count);
    *total = 0;
    if (available) {
        for (EGLint i = 0; i < count; ++i) {
            const char *text = extensions(pool[i], EGL_EXTENSIONS);
            if (!text || !strstr(text, "EGL_MESA_device_software")) continue;
            if (devices && *total >= maximum) break;
            if (devices) devices[*total] = pool[i];
            ++*total;
        }
    }
    free(pool);
    return available;
}

__eglMustCastToProperFunctionPointerType eglGetProcAddress(const char *name) {
    if (!original_lookup) {
        void *library = dlopen("libEGL.so.1", RTLD_NOW | RTLD_LOCAL);
        if (!library) return NULL;
        original_lookup = (PFNEGLGETPROCADDRESSPROC) dlsym(library, "eglGetProcAddress");
        if (!original_lookup) return NULL;
    }
    if (!strcmp(name, "eglQueryDevicesEXT"))
        return (__eglMustCastToProperFunctionPointerType) software_devices;
    return original_lookup(name);
}
