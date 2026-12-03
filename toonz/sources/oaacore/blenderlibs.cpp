// OAA: see oaa/blenderlibs.h.

#include "oaa/blenderlibs.h"

#if defined(__linux__)

#include <link.h>
#include <sys/stat.h>
#include <unistd.h>

#include <cerrno>
#include <climits>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

namespace {

const char kTbb[]       = "libtbb.so.12";
const char kTbbMalloc[] = "libtbbmalloc.so.2";
const char kGuardVar[]  = "OAA_BPY_LIBS_PRELOADED";

bool isFile(const std::string &path) {
  struct stat st;
  return ::stat(path.c_str(), &st) == 0 && S_ISREG(st.st_mode);
}

std::string canonicalPath(const std::string &path) {
  char buf[PATH_MAX];
  return ::realpath(path.c_str(), buf) ? std::string(buf) : path;
}

std::string executableDir() {
  char buf[PATH_MAX];
  const ssize_t n = ::readlink("/proc/self/exe", buf, sizeof(buf) - 1);
  if (n <= 0) return {};
  buf[n]                 = '\0';
  const std::string path = buf;
  const auto slash       = path.rfind('/');
  return slash == std::string::npos ? std::string() : path.substr(0, slash);
}

std::vector<std::string> splitPathList(const char *list) {
  std::vector<std::string> out;
  if (!list) return out;
  std::string current;
  for (const char *p = list;; ++p) {
    if (*p == ':' || *p == '\0') {
      if (!current.empty()) out.push_back(current);
      current.clear();
      if (*p == '\0') break;
    } else
      current += *p;
  }
  return out;
}

// The directory holding bpy's bundled shared libraries, or "" if not found.
std::string findBpyLibDir() {
  if (const char *dir = std::getenv("OAA_BPY_LIB_DIR"))
    if (*dir && isFile(std::string(dir) + "/" + kTbb)) return dir;

  std::vector<std::string> roots = splitPathList(std::getenv("OAA_PYTHONPATH"));
  const std::string exeDir       = executableDir();
  if (!exeDir.empty()) roots.push_back(exeDir + "/oaa-python/site-packages");

  for (const std::string &root : roots) {
    const std::string lib = root + "/bpy/lib";
    if (isFile(lib + "/" + kTbb)) return lib;
  }
  return {};
}

int findLoadedTbb(struct dl_phdr_info *info, size_t, void *data) {
  const char *name = info->dlpi_name;
  if (!name || !*name) return 0;
  const char *base = std::strrchr(name, '/');
  base             = base ? base + 1 : name;
  if (std::strcmp(base, kTbb) != 0) return 0;
  *static_cast<std::string *>(data) = name;
  return 1;  // stop iterating
}

}  // namespace

namespace oaa {

void ensureBlenderSharedLibraries(int, char *argv[]) {
  if (std::getenv(kGuardVar)) return;  // already re-executed once

  const std::string bpyLib = findBpyLibDir();
  if (bpyLib.empty()) return;

  std::string loadedTbb;
  ::dl_iterate_phdr(findLoadedTbb, &loadedTbb);
  if (loadedTbb.empty()) return;  // bpy will load its own copy

  const std::string bpyTbb = bpyLib + "/" + kTbb;
  if (canonicalPath(loadedTbb) == canonicalPath(bpyTbb)) return;

  std::string preload = bpyTbb;
  if (isFile(bpyLib + "/" + kTbbMalloc)) preload += ":" + bpyLib + "/" + kTbbMalloc;
  if (const char *old = std::getenv("LD_PRELOAD"))
    if (*old) preload += std::string(":") + old;

  ::setenv("LD_PRELOAD", preload.c_str(), 1);
  ::setenv(kGuardVar, "1", 1);
  ::execv("/proc/self/exe", argv);

  // Only reached if exec failed. Carry on: everything but bpy still works.
  std::fprintf(stderr, "OAA: could not restart with Blender's TBB preloaded (%s)\n",
               std::strerror(errno));
}

}  // namespace oaa

#else

namespace oaa {
void ensureBlenderSharedLibraries(int, char *[]) {}
}  // namespace oaa

#endif
