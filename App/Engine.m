#import "Engine.h"
#import <Python/Python.h>
#include <signal.h>

extern PyObject *PyInit_cch_router(void);      // rust/cch, linked in as a static library

static BOOL running = NO;

static NSString *failure(NSString *what, PyStatus status) {
    return [NSString stringWithFormat:@"%@: %s", what, status.err_msg ?: "unknown"];
}

static PyStatus setText(PyConfig *config, wchar_t **field, NSString *text) {
    return PyConfig_SetBytesString(config, field, text.fileSystemRepresentation);
}

/// Lets Python import from a folder. Only after Python has started: starting works out the search path afresh.
static BOOL addPath(NSString *path) {
    PyObject *list = PySys_GetObject("path"), *folder = PyUnicode_DecodeFSDefault(path.fileSystemRepresentation);
    BOOL added = list && folder && PyList_Append(list, folder) == 0;
    Py_XDECREF(folder);
    return added;
}

/// The Python error that just happened, as text.
static NSString *pythonError(void) {
    PyObject *error = PyErr_GetRaisedException();
    if (!error) return @"unknown error";
    PyErr_DisplayException(error);             // the full traceback goes to the system log
    PyObject *text = PyObject_Repr(error);
    const char *c = text ? PyUnicode_AsUTF8(text) : NULL;
    NSString *s = c ? @(c) : @"unknown error";
    Py_XDECREF(text); Py_DECREF(error);
    return s;
}

NSString *EngineStart(NSString *data, NSString *folder, NSString *cache) {
    NSString *app = NSBundle.mainBundle.resourcePath;
    if (PyImport_AppendInittab("cch_router", PyInit_cch_router) < 0) return @"The router could not be registered";

    PyPreConfig pre; PyPreConfig_InitIsolatedConfig(&pre); pre.utf8_mode = 1;
    PyStatus status = Py_PreInitialize(&pre);
    if (PyStatus_Exception(status)) return failure(@"Python could not be prepared", status);

    PyConfig config; PyConfig_InitIsolatedConfig(&config);
    config.use_system_logger = 1; config.buffered_stdio = 0;
    config.install_signal_handlers = 0;        // the app decides what signals do
    signal(SIGPIPE, SIG_IGN);                  // the page gave up on a request: an error for that request, not the end of the app
    config.write_bytecode = 1;                 // compiled once into the cache folder: later starts are faster
    status = setText(&config, &config.home, [app stringByAppendingPathComponent:@"python"]);
    if (!PyStatus_Exception(status)) status = setText(&config, &config.pycache_prefix, cache);
    if (!PyStatus_Exception(status)) status = PyConfig_Read(&config);
    if (!PyStatus_Exception(status)) status = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);
    if (PyStatus_Exception(status)) return failure(@"Python could not start", status);

    NSString *problem = nil;
    BOOL found = addPath([app stringByAppendingPathComponent:@"app_packages"]) && addPath([app stringByAppendingPathComponent:@"engine"]);
    PyObject *module = found ? PyImport_ImportModule("main") : NULL;
    PyObject *result = module ? PyObject_CallMethod(module, "start", "ss", data.UTF8String, folder.UTF8String) : NULL;
    if (!result) problem = pythonError();
    Py_XDECREF(result); Py_XDECREF(module);
    running = problem == nil;
    PyEval_SaveThread();                       // from here on the server's own threads take turns
    return problem;
}

void EngineServe(void) {
    if (!running) return;
    PyGILState_STATE gil = PyGILState_Ensure();
    PyObject *module = PyImport_ImportModule("main");
    PyObject *result = module ? PyObject_CallMethod(module, "serve", NULL) : NULL;
    if (!result) NSLog(@"Rasta engine: %@", pythonError());
    Py_XDECREF(result); Py_XDECREF(module);
    PyGILState_Release(gil);
}
