#pragma once

// OAA: the embedded CPython interpreter.
//
// OAA embeds Python to run its agent runtime (MCP server, orchestrator) and
// Blender (`bpy`). The interpreter is initialised once on the main thread.
// Afterwards the main thread does NOT hold the GIL, so Python worker threads
// run freely and can call back into the main thread (oaa/mainthread.h).
//
// The `_oaacore` module (built into the executable) exposes the engine to
// Python. Python-side code lives in the `oaa` package (repository root).

#ifndef OAA_PYTHONHOST_H
#define OAA_PYTHONHOST_H

#include <QString>
#include <QStringList>

namespace oaa {
namespace python {

// Start the interpreter. Search paths, in order: $OAA_PYTHONPATH entries,
// <exe>/oaa-python, <exe>/oaa-python/site-packages, and the folder above the
// stuff folder when it contains the `oaa` package (development trees).
// $OAA_PYTHONHOME overrides the Python home; otherwise <exe>/python is used if
// present, then Python's own defaults.
bool initialize(QString *error);
bool isInitialized();

// Run Python the way the `python` command does. Each call takes the GIL
// itself. Call these from a worker thread when the Python code may call back
// into the main thread. The result is a process-style exit code.
int runModule(const QString &module, const QStringList &args);
int runCode(const QString &code);
int runFile(const QString &path, const QStringList &args);

// Shut the interpreter down. Call on the main thread after workers finish.
void finalize();

}  // namespace python
}  // namespace oaa

#endif  // OAA_PYTHONHOST_H
