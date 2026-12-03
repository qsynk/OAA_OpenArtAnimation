// OAA: headless Toonz engine initialisation. See include/oaa/engine.h.

#include "oaa/engine.h"

#include "tcommon.h"
#include "tenv.h"
#include "tfilepath.h"
#include "timagecache.h"
#include "tiio_std.h"
#include "tnzimage.h"
#include "tnzsound.h"
#include "tpalette.h"
#include "tsimplecolorstyles.h"
#include "tsystem.h"
#include "tthread.h"
#include "tunit.h"
#include "tvectorbrushstyle.h"

#include "stdfx/shaderfx.h"
#include "toonz/imagestyles.h"
#include "toonz/preferences.h"
#include "toonz/toonzfolders.h"
#include "toonz/tproject.h"

#include <QCoreApplication>
#include <QDir>
#include <QFileInfo>

DV_IMPORT_API void initStdFx();
DV_IMPORT_API void initColorFx();

namespace {

bool g_initialized = false;

double currentCameraSize() { return 12.0; }

bool isStuffDir(const QString &path) {
  return !path.isEmpty() && QFileInfo(path + "/profiles").isDir() &&
         QFileInfo(path + "/config").isDir();
}

// Dev builds run from toonz/build/bin; the source tree's stuff folder is a
// few levels up. Packaged builds use portablestuff next to the executable.
QString findStuffNearExecutable() {
  QDir dir(QCoreApplication::applicationDirPath());
  for (int depth = 0; depth < 6; ++depth) {
    for (const char *name : {"portablestuff", "stuff"}) {
      const QString candidate = dir.absoluteFilePath(name);
      if (isStuffDir(candidate)) return candidate;
    }
    if (!dir.cdUp()) break;
  }
  return QString();
}

}  // namespace

namespace oaa {

bool isEngineInitialized() { return g_initialized; }

bool initHeadlessEngine(const char *argv0, const EngineOptions &options,
                        QString *error) {
  if (g_initialized) return true;

  TThread::init();

  // Same values as tcomposer and the GUI (toonz/main.cpp).
  TEnv::setRootVarName("TOONZROOT");
  TEnv::setSystemVarPrefix("TOONZ");
  TEnv::setApplicationFileName(argv0);
  TEnv::initUserStuffDir();

  QCoreApplication::setOrganizationName("OAA");
  QCoreApplication::setOrganizationDomain("");
  QCoreApplication::setApplicationName(
      QString::fromStdString(TEnv::getApplicationName()));

  TSystem::hasMainLoop(true);

  QString stuff = options.stuffDir;
  if (stuff.isEmpty()) stuff = qEnvironmentVariable("OAA_STUFF_DIR");
  if (stuff.isEmpty()) {
    const TFilePath configured = TEnv::getStuffDir();
    if (!configured.isEmpty() && isStuffDir(configured.getQString()))
      stuff = configured.getQString();
  }
  if (stuff.isEmpty()) stuff = findStuffNearExecutable();
  if (!isStuffDir(stuff)) {
    if (error)
      *error = QString("OAA: no usable stuff folder (tried '%1'). Pass "
                       "--stuff-dir or set OAA_STUFF_DIR.")
                   .arg(stuff);
    return false;
  }
  TEnv::setStuffDir(TFilePath(QDir(stuff).absolutePath().toStdWString()));

  Preferences::instance();
  TMeasureManager::instance()->addCameraMeasures(currentCameraSize);

  for (const TFilePath &root : ToonzFolder::getProjectsFolders())
    TProjectManager::instance()->addProjectsRoot(root);

  const TFilePath library = ToonzFolder::getLibraryFolder();
  TRasterImagePatternStrokeStyle::setRootDir(library);
  TVectorImagePatternStrokeStyle::setRootDir(library);
  TVectorBrushStyle::setRootDir(library);
  TPalette::setRootDir(library);
  TImageStyle::setLibraryDir(library);

  TFilePath cacheRoot = ToonzFolder::getCacheRootFolder();
  if (cacheRoot.isEmpty()) cacheRoot = TEnv::getStuffDir() + "cache";
  TImageCache::instance()->setRootDir(cacheRoot);

  Tiio::defineStd();
  initImageIo();
  initSoundIo();
  initStdFx();
  initColorFx();
  loadShaderInterfaces(library + TFilePath("shaders"));

  g_initialized = true;
  return true;
}

}  // namespace oaa
