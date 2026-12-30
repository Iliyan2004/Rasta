/* The Android counterpart of App/Engine.m: starts the routing engine (Python, in this process) and its server on 127.0.0.1. */
#include <Python.h>
#include <jni.h>
#include <signal.h>
#include <stdio.h>
#include <android/log.h>

static int running = 0;

static jstring text(JNIEnv *env, const char *s) { return (*env)->NewStringUTF(env, s); }

static jstring failure(JNIEnv *env, const char *what, PyStatus status) {
    char b[512]; snprintf(b, sizeof b, "%s: %s", what, status.err_msg ? status.err_msg : "unknown");
    return text(env, b);
}

/* Lets Python import from a folder. Only after Python has started: starting works out the search path afresh. */
static int add_path(const char *path) {
    PyObject *list = PySys_GetObject("path"), *folder = PyUnicode_DecodeFSDefault(path);
    int added = list && folder && PyList_Append(list, folder) == 0;
    Py_XDECREF(folder);
    return added;
}

/* The Python error that just happened, as text. The full traceback goes to the system log. */
static void python_error(char *out, size_t n) {
    PyObject *error = PyErr_GetRaisedException();
    snprintf(out, n, "unknown error");
    if (!error) return;
    PyErr_DisplayException(error);
    PyObject *t = PyObject_ASCII(error);
    const char *c = t ? PyUnicode_AsUTF8(t) : NULL;
    if (c) snprintf(out, n, "%s", c);
    Py_XDECREF(t); Py_DECREF(error); PyErr_Clear();
}

/* app: holds python/, app_packages/, engine/, web/ and data/; folder: writable, holds what is yours. Returns what went wrong, or null. */
JNIEXPORT jstring JNICALL Java_app_rasta_islamabad_Engine_begin(JNIEnv *env, jclass c, jstring japp, jstring jfolder, jstring jcache) {
    const char *app = (*env)->GetStringUTFChars(env, japp, NULL), *folder = (*env)->GetStringUTFChars(env, jfolder, NULL), *cache = (*env)->GetStringUTFChars(env, jcache, NULL);
    char path[4096], problem[1024];

    PyPreConfig pre; PyPreConfig_InitIsolatedConfig(&pre); pre.utf8_mode = 1;
    PyStatus status = Py_PreInitialize(&pre);
    if (PyStatus_Exception(status)) return failure(env, "Python could not be prepared", status);

    PyConfig config; PyConfig_InitIsolatedConfig(&config);
    config.buffered_stdio = 0;
    config.install_signal_handlers = 0;
    signal(SIGPIPE, SIG_IGN);          /* the page gave up on a request: an error for that request, not the end of the app */
    config.write_bytecode = 1;         /* compiled once into the cache folder: later starts are faster */
    snprintf(path, sizeof path, "%s/python", app);
    status = PyConfig_SetBytesString(&config, &config.home, path);
    if (!PyStatus_Exception(status)) status = PyConfig_SetBytesString(&config, &config.pycache_prefix, cache);
    if (!PyStatus_Exception(status)) status = PyConfig_Read(&config);
    if (!PyStatus_Exception(status)) status = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);
    if (PyStatus_Exception(status)) return failure(env, "Python could not start", status);

    snprintf(path, sizeof path, "%s/app_packages", app);
    int found = add_path(path);
    snprintf(path, sizeof path, "%s/engine", app);
    found = found && add_path(path);
    snprintf(path, sizeof path, "%s/data", app);
    PyObject *module = found ? PyImport_ImportModule("main") : NULL;
    PyObject *result = module ? PyObject_CallMethod(module, "start", "ss", path, folder) : NULL;
    if (!result) python_error(problem, sizeof problem);
    running = result != NULL;
    Py_XDECREF(result); Py_XDECREF(module);
    PyEval_SaveThread();               /* from here on the server's own threads take turns */
    (*env)->ReleaseStringUTFChars(env, japp, app); (*env)->ReleaseStringUTFChars(env, jfolder, folder); (*env)->ReleaseStringUTFChars(env, jcache, cache);
    return running ? NULL : text(env, problem);
}

/* Makes sure the server still answers. */
JNIEXPORT void JNICALL Java_app_rasta_islamabad_Engine_again(JNIEnv *env, jclass c) {
    if (!running) return;
    char problem[1024];
    PyGILState_STATE gil = PyGILState_Ensure();
    PyObject *module = PyImport_ImportModule("main");
    PyObject *result = module ? PyObject_CallMethod(module, "serve", NULL) : NULL;
    if (!result) { python_error(problem, sizeof problem); __android_log_print(ANDROID_LOG_ERROR, "Rasta", "engine: %s", problem); }
    Py_XDECREF(result); Py_XDECREF(module);
    PyGILState_Release(gil);
}
