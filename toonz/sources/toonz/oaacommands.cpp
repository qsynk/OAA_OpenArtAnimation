// OAA: commands in the GUI's "OAA" menu.
//
// MI_OAASelfTest runs the Phase 0 self-test (oaa.selftest) inside the GUI
// process: embedded Python, engine bindings called through the GUI thread,
// Blender (bpy) rendering and Line Art, and the MCP server. Python runs on a
// worker thread so the GUI stays responsive and can serve main-thread calls.
//
// Automation: with OAA_GUI_SELFTEST=<dir> set, main.cpp runs this command at
// startup; the report goes to <dir> and the GUI quits with the test's exit
// code instead of showing a dialog. CI uses this to test the full GUI process.

#include "toonzqt/dvdialog.h"
#include "toonzqt/menubarcommand.h"

#ifdef OAA_WITH_PYTHON
#include "oaa/pythonhost.h"
#endif

#include <QCoreApplication>
#include <QDir>
#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QObject>
#include <QThread>

#include <cstdio>

#include <memory>

namespace {

#ifdef OAA_WITH_PYTHON
QString formatReport(const QString &reportPath, int exitCode) {
  QFile file(reportPath);
  if (!file.open(QIODevice::ReadOnly))
    return QObject::tr("The OAA self-test did not produce a report (exit code %1).\n"
                       "See the terminal output for details.")
        .arg(exitCode);

  const QJsonObject report = QJsonDocument::fromJson(file.readAll()).object();
  QString text = report.value("ok").toBool()
                     ? QObject::tr("OAA self-test passed.\n\n")
                     : QObject::tr("OAA self-test FAILED.\n\n");
  for (const QJsonValue &v : report.value("checks").toArray()) {
    const QJsonObject check = v.toObject();
    const bool ok           = check.value("ok").toBool();
    const bool required     = check.value("required").toBool();
    const QString status    = ok ? "PASS" : (required ? "FAIL" : "SKIP");
    text += QString("[%1] %2").arg(status, check.value("check").toString());
    if (!ok) text += "  " + check.value("error").toString();
    text += "\n";
  }
  text += "\n" + QObject::tr("Report: %1").arg(QDir::toNativeSeparators(reportPath));
  return text;
}
#endif

class OAASelfTestCommand final : public MenuItemHandler {
public:
  OAASelfTestCommand() : MenuItemHandler("MI_OAASelfTest") {}

  void execute() override {
#ifdef OAA_WITH_PYTHON
    static bool running = false;
    if (running) {
      DVGui::info(QObject::tr("The OAA self-test is already running."));
      return;
    }

    const QString autoDir = qEnvironmentVariable("OAA_GUI_SELFTEST");
    const bool automated  = !autoDir.isEmpty();

    QString error;
    if (!oaa::python::initialize(&error)) {
      if (automated) {
        std::fprintf(stderr, "OAA self-test: %s\n", error.toLocal8Bit().constData());
        QCoreApplication::exit(4);
      } else
        DVGui::warning(error);
      return;
    }

    const QString outDir =
        automated ? autoDir : QDir::temp().filePath("oaa-selftest-gui");
    running       = true;
    auto exitCode = std::make_shared<int>(1);

    QThread *worker = QThread::create([outDir, exitCode]() {
      *exitCode = oaa::python::runModule(
          "oaa.selftest", {"--require-embedded", "--output-dir", outDir});
    });
    // qApp as context: the slot runs on the GUI thread, not the worker.
    QObject::connect(worker, &QThread::finished, qApp,
                     [worker, outDir, exitCode, automated]() {
      running = false;
      worker->deleteLater();
      const QString text =
          formatReport(QDir(outDir).filePath("selftest_report.json"), *exitCode);
      if (automated) {
        std::fprintf(stderr, "%s\n", text.toLocal8Bit().constData());
        std::fflush(stderr);
        QCoreApplication::exit(*exitCode);
      } else if (*exitCode == 0)
        DVGui::info(text);
      else
        DVGui::warning(text);
    });
    worker->start();
#else
    DVGui::warning(QObject::tr(
        "This OAA build does not include the embedded Python runtime.\n"
        "Rebuild with -DWITH_OAA_PYTHON=ON."));
#endif
  }
} oaaSelfTestCommand;

}  // namespace
