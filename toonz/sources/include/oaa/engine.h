#pragma once

// OAA: start the Toonz engine (scene model, image/sound I/O, FX, shaders)
// without the GUI. Used by oaa-headless; mirrors the initialisation sequence
// of tcomposer (toonz/sources/tcomposer/tcomposer.cpp).

#ifndef OAA_ENGINE_H
#define OAA_ENGINE_H

#include <QString>

namespace oaa {

struct EngineOptions {
  // Stuff folder to use. Empty: $OAA_STUFF_DIR, then the configured TOONZROOT,
  // then a "stuff" folder found next to or above the executable (dev builds).
  QString stuffDir;
};

// Must be called on the main thread after the QApplication is created.
// Returns false and sets *error on failure.
bool initHeadlessEngine(const char *argv0, const EngineOptions &options,
                        QString *error);

bool isEngineInitialized();

}  // namespace oaa

#endif  // OAA_ENGINE_H
