// OAA: oaa-headless -- the OAA engine and Python runtime without the GUI.
//
//   oaa-headless --selftest                 run the Phase 0 self-test
//   oaa-headless --serve-mcp [--stdio] ...  run the MCP server
//   oaa-headless -m MODULE [args...]        run a Python module
//   oaa-headless -c CODE                    run Python code
//   oaa-headless SCRIPT.py [args...]        run a Python script
//
// Common options (before the command): --stuff-dir DIR
//
// Python runs on a worker thread while the Qt main thread runs the event
// loop, the same threading model as the GUI: engine calls from Python are
// marshalled to the main thread (oaa/mainthread.h).

#include "oaa/blenderlibs.h"
#include "oaa/engine.h"
#include "oaa/pythonhost.h"

#include <QApplication>
#include <QMetaObject>
#include <QStringList>

#include <cstdio>
#include <cstdlib>
#include <thread>

namespace {

void printUsage() {
  std::fputs(
      "usage: oaa-headless [--stuff-dir DIR] COMMAND\n"
      "\n"
      "commands:\n"
      "  --selftest [args]        run the OAA self-test (oaa.selftest)\n"
      "  --serve-mcp [args]       run the OAA MCP server (oaa.mcp); --stdio for stdio\n"
      "  -m MODULE [args]         run a Python module\n"
      "  -c CODE                  run Python code\n"
      "  SCRIPT.py [args]         run a Python script\n",
      stderr);
}

enum class Mode { None, Module, Code, File };

}  // namespace

int main(int argc, char *argv[]) {
  oaa::ensureBlenderSharedLibraries(argc, argv);

#ifndef _WIN32
  if (qEnvironmentVariableIsEmpty("QT_QPA_PLATFORM") &&
      qEnvironmentVariableIsEmpty("DISPLAY") &&
      qEnvironmentVariableIsEmpty("WAYLAND_DISPLAY"))
    qputenv("QT_QPA_PLATFORM", "offscreen");
#endif
  QApplication app(argc, argv);

  QStringList args = app.arguments();
  args.removeFirst();

  oaa::EngineOptions engineOptions;
  Mode mode = Mode::None;
  QString target;
  QStringList rest;

  while (!args.isEmpty()) {
    const QString a = args.takeFirst();
    if (a == "--stuff-dir" && !args.isEmpty()) {
      engineOptions.stuffDir = args.takeFirst();
    } else if (a == "-h" || a == "--help") {
      printUsage();
      return 0;
    } else if (a == "--selftest") {
      mode = Mode::Module, target = "oaa.selftest", rest = args;
      rest.prepend("--require-embedded");
      break;
    } else if (a == "--serve-mcp") {
      mode = Mode::Module, target = "oaa.mcp", rest = args;
      break;
    } else if (a == "-m" && !args.isEmpty()) {
      mode = Mode::Module, target = args.takeFirst(), rest = args;
      break;
    } else if (a == "-c" && !args.isEmpty()) {
      mode = Mode::Code, target = args.takeFirst();
      break;
    } else if (!a.startsWith("-")) {
      mode = Mode::File, target = a, rest = args;
      break;
    } else {
      std::fprintf(stderr, "oaa-headless: unknown option %s\n", qPrintable(a));
      printUsage();
      return 2;
    }
  }
  if (mode == Mode::None) {
    printUsage();
    return 2;
  }

  QString error;
  if (!oaa::initHeadlessEngine(argv[0], engineOptions, &error)) {
    std::fprintf(stderr, "%s\n", qPrintable(error));
    return 3;
  }
  if (!oaa::python::initialize(&error)) {
    std::fprintf(stderr, "%s\n", qPrintable(error));
    return 4;
  }

  int exitCode = 0;
  std::thread worker([&]() {
    switch (mode) {
    case Mode::Module:
      exitCode = oaa::python::runModule(target, rest);
      break;
    case Mode::Code:
      exitCode = oaa::python::runCode(target);
      break;
    case Mode::File:
      exitCode = oaa::python::runFile(target, rest);
      break;
    case Mode::None:
      break;
    }
    const int code = exitCode;
    QMetaObject::invokeMethod(&app, [code]() { QCoreApplication::exit(code); },
                              Qt::QueuedConnection);
  });

  const int loopCode = app.exec();
  worker.join();
  std::fflush(stdout);
  std::fflush(stderr);

  // Blender (bpy) does not support being torn down and re-initialised inside a
  // process, and its atexit handlers can stall interpreter shutdown. Leave the
  // interpreter running and exit directly; the OS reclaims everything.
  std::_Exit(loopCode);
}
