// OAA: embedded CPython host and the `_oaacore` module. See
// include/oaa/pythonhost.h.

// Python's headers use `slots` as an identifier, which Qt defines as a macro,
// so they must come before any Qt header.
#include <pybind11/embed.h>
#include <pybind11/stl.h>

#include "oaa/pythonhost.h"

#include "oaa/engine.h"
#include "oaa/mainthread.h"

#include "tenv.h"
#include "tfilepath.h"
#include "tfx.h"

#include <QCoreApplication>
#include <QDir>
#include <QFileInfo>
#include <QGuiApplication>
#include <QThread>

#include <cstdio>
#include <string>
#include <vector>

namespace py = pybind11;

namespace {

PyThreadState *g_mainThreadState = nullptr;
bool g_initialized               = false;

std::wstring toWide(const QString &s) { return s.toStdWString(); }

QString exeDir() { return QCoreApplication::applicationDirPath(); }

// Packaged builds ship a Python distribution in <exe>/python.
bool isPackagedHome(const QString &home) {
  const QString zip =
      QString("python%1%2.zip").arg(PY_MAJOR_VERSION).arg(PY_MINOR_VERSION);
  return QFileInfo(home + "/" + zip).isFile() || QFileInfo(home + "/Lib/os.py").isFile();
}

QStringList extraSearchPaths() {
  QStringList paths;
  for (const QString &p : qEnvironmentVariable("OAA_PYTHONPATH")
                              .split(QDir::listSeparator(), Qt::SkipEmptyParts))
    paths << QDir(p).absolutePath();

  const QString bundled = exeDir() + "/oaa-python";
  if (QFileInfo(bundled).isDir()) paths << bundled;

  // Development trees: <repo>/stuff is the stuff folder and <repo>/oaa the package.
  const TFilePath stuff = TEnv::getStuffDir();
  if (!stuff.isEmpty()) {
    QDir repo(stuff.getQString());
    if (repo.cdUp() && QFileInfo(repo.absoluteFilePath("oaa/__init__.py")).isFile())
      paths << repo.absolutePath();
  }
  paths.removeDuplicates();
  return paths;
}

QStringList extraSiteDirs() {
  QStringList dirs;
  const QString site = exeDir() + "/oaa-python/site-packages";
  if (QFileInfo(site).isDir()) dirs << site;
  return dirs;
}

int exitCodeFrom(py::error_already_set &e) {
  if (e.matches(PyExc_SystemExit)) {
    py::object code = e.value().attr("code");
    if (code.is_none()) return 0;
    if (py::isinstance<py::int_>(code)) return code.cast<int>();
    py::print(code, py::arg("file") = py::module_::import("sys").attr("stderr"));
    return 1;
  }
  e.restore();
  PyErr_Print();
  return 1;
}

void setArgv(const QString &argv0, const QStringList &args) {
  py::list argv;
  argv.append(argv0.toStdString());
  for (const QString &a : args) argv.append(a.toStdString());
  py::module_::import("sys").attr("argv") = argv;
}

}  // namespace

// ---------------------------------------------------------------------------
// _oaacore: the engine API seen from Python. Phase 0 exposes diagnostics; the
// command API is added in Phase 1 (doc/oaa/DESIGN.md §4).

PYBIND11_EMBEDDED_MODULE(_oaacore, m) {
  m.doc() = "OAA engine bindings (available only inside OAA executables).";

  m.def(
      "app_info",
      []() {
        std::vector<std::pair<std::string, std::string>> info;
        {
          py::gil_scoped_release release;
          info = oaa::runOnMainThread([]() {
          std::vector<std::pair<std::string, std::string>> kv;
          kv.emplace_back("app_name", TEnv::getApplicationName());
          kv.emplace_back("app_full_name", TEnv::getApplicationFullName());
          kv.emplace_back("app_version", TEnv::getApplicationVersion());
          kv.emplace_back("stuff_dir", TEnv::getStuffDir().getQString().toStdString());
          kv.emplace_back("qt_version", qVersion());
          kv.emplace_back("qt_platform",
                          QGuiApplication::platformName().toStdString());
          kv.emplace_back("engine_initialized",
                          oaa::isEngineInitialized() ? "true" : "false");
          return kv;
          });
        }
        py::dict d;
        for (auto &[k, v] : info) d[py::str(k)] = py::str(v);
        return d;
      },
      "Application, engine and Qt information.");

  m.def(
      "run_on_main_thread_check",
      []() {
        const bool calledFromMain = oaa::isMainThread();
        bool ranOnMain            = false;
        {
          py::gil_scoped_release release;
          ranOnMain = oaa::runOnMainThread([]() { return oaa::isMainThread(); });
        }
        py::dict d;
        d["called_from_main_thread"] = calledFromMain;
        d["executed_on_main_thread"] = ranOnMain;
        return d;
      },
      "Round-trip a call through the Qt main thread (threading self-check).");

  m.def(
      "fx_available",
      [](const std::string &fxId) {
        py::gil_scoped_release release;
        return oaa::runOnMainThread([&fxId]() {
          TFxP fx(TFx::create(fxId));
          return fx.getPointer() != nullptr;
        });
      },
      py::arg("fx_id"),
      "True if an FX with this identifier (e.g. 'STD_glowFx') is registered.");
}

// ---------------------------------------------------------------------------

namespace oaa {
namespace python {

bool isInitialized() { return g_initialized; }

bool initialize(QString *error) {
  if (g_initialized) return true;

  QString home = qEnvironmentVariable("OAA_PYTHONHOME");
  if (home.isEmpty() && QFileInfo(exeDir() + "/python").isDir())
    home = exeDir() + "/python";
  const bool packaged = !home.isEmpty() && isPackagedHome(home);

  PyConfig config;
  if (packaged)
    PyConfig_InitIsolatedConfig(&config);  // ignore the user's PYTHON* variables
  else
    PyConfig_InitPythonConfig(&config);
  config.install_signal_handlers = 0;  // the Qt application owns signals
  config.parse_argv              = 0;

  PyStatus status = PyConfig_SetString(
      &config, &config.program_name,
      toWide(QCoreApplication::applicationFilePath()).c_str());
  if (!PyStatus_Exception(status) && !home.isEmpty())
    status = PyConfig_SetString(&config, &config.home, toWide(home).c_str());

  if (!PyStatus_Exception(status) && packaged) {
    const QString zip =
        QString("python%1%2.zip").arg(PY_MAJOR_VERSION).arg(PY_MINOR_VERSION);
    config.module_search_paths_set = 1;
    for (const QString &p : {home + "/" + zip, home, home + "/Lib", home + "/DLLs",
                             home + "/Lib/site-packages"}) {
      if (PyStatus_Exception(status)) break;
      status = PyWideStringList_Append(&config.module_search_paths,
                                       toWide(QDir::toNativeSeparators(p)).c_str());
    }
  }
  if (PyStatus_Exception(status)) {
    if (error)
      *error = QString("OAA: Python configuration failed: %1")
                   .arg(status.err_msg ? status.err_msg : "unknown error");
    PyConfig_Clear(&config);
    return false;
  }

  try {
    // Takes ownership of `config` (clears it).
    py::initialize_interpreter(&config, 0, nullptr, false);
  } catch (const std::exception &e) {
    if (error) *error = QString("OAA: Python failed to start: %1").arg(e.what());
    return false;
  }

  try {
    py::module_ sys  = py::module_::import("sys");
    py::module_ site = py::module_::import("site");
    py::list path    = sys.attr("path");
    const QStringList extra = extraSearchPaths();
    for (int i = extra.size() - 1; i >= 0; --i)
      path.attr("insert")(0, QDir::toNativeSeparators(extra[i]).toStdString());
    for (const QString &d : extraSiteDirs())
      site.attr("addsitedir")(QDir::toNativeSeparators(d).toStdString());
    py::module_::import("_oaacore");
  } catch (py::error_already_set &e) {
    if (error) *error = QString("OAA: Python path setup failed: %1").arg(e.what());
    py::finalize_interpreter();
    return false;
  }

  // Hand the GIL back so Python worker threads can run.
  g_mainThreadState = PyEval_SaveThread();
  g_initialized     = true;
  return true;
}

int runModule(const QString &module, const QStringList &args) {
  if (!g_initialized) return 1;
  py::gil_scoped_acquire gil;
  try {
    setArgv(module, args);
    py::module_::import("runpy").attr("run_module")(
        module.toStdString(), py::arg("run_name") = "__main__",
        py::arg("alter_sys") = true);
    return 0;
  } catch (py::error_already_set &e) {
    return exitCodeFrom(e);
  }
}

int runCode(const QString &code) {
  if (!g_initialized) return 1;
  py::gil_scoped_acquire gil;
  try {
    setArgv("-c", {});
    py::exec(code.toStdString(), py::module_::import("__main__").attr("__dict__"));
    return 0;
  } catch (py::error_already_set &e) {
    return exitCodeFrom(e);
  }
}

int runFile(const QString &path, const QStringList &args) {
  if (!g_initialized) return 1;
  py::gil_scoped_acquire gil;
  try {
    setArgv(path, args);
    py::module_::import("runpy").attr("run_path")(
        QDir::toNativeSeparators(path).toStdString(),
        py::arg("run_name") = "__main__");
    return 0;
  } catch (py::error_already_set &e) {
    return exitCodeFrom(e);
  }
}

void finalize() {
  if (!g_initialized) return;
  PyEval_RestoreThread(g_mainThreadState);
  g_mainThreadState = nullptr;
  g_initialized     = false;
  py::finalize_interpreter();
}

}  // namespace python
}  // namespace oaa
