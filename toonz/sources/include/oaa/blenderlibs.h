#pragma once

// OAA: make Blender's (bpy's) shared libraries loadable inside OAA processes.

namespace oaa {

// Linux: bpy ships a newer oneTBB (libtbb.so.12) than the system copy that
// OpenCV links. Both have the same soname, so once the system copy is loaded,
// bpy's libraries bind to it and fail to import with undefined symbols.
//
// When an older libtbb is already mapped and bpy's copy can be found (in
// OAA_BPY_LIB_DIR, in an OAA_PYTHONPATH entry, or in <exe dir>/oaa-python/
// site-packages), the process re-executes itself once with bpy's TBB in
// LD_PRELOAD. oneTBB stays backward compatible within libtbb.so.12, so OpenCV
// works with the newer copy.
//
// Call it first thing in main(), before any thread or QApplication exists.
// It returns when no re-exec is needed, or if the re-exec fails. On other
// platforms it does nothing.
void ensureBlenderSharedLibraries(int argc, char *argv[]);

}  // namespace oaa
