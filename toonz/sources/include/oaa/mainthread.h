#pragma once

// OAA: run work on the Qt main (GUI) thread from any thread.
//
// OpenToonz's scene model is not thread-safe and is owned by the main thread.
// Agent requests arrive on Python worker threads (MCP server, orchestrator),
// so every scene access is marshalled here. Calls made on the main thread run
// immediately. Exceptions thrown by the work are rethrown in the caller.

#ifndef OAA_MAINTHREAD_H
#define OAA_MAINTHREAD_H

#include <QCoreApplication>
#include <QMetaObject>
#include <QThread>

#include <exception>
#include <optional>
#include <stdexcept>
#include <type_traits>
#include <utility>

namespace oaa {

inline bool isMainThread() {
  QCoreApplication *app = QCoreApplication::instance();
  return app && QThread::currentThread() == app->thread();
}

template <typename F>
auto runOnMainThread(F &&fn) -> std::invoke_result_t<F &> {
  using R = std::invoke_result_t<F &>;

  QCoreApplication *app = QCoreApplication::instance();
  if (!app)
    throw std::runtime_error("OAA: no QCoreApplication; cannot reach the main thread");
  if (QThread::currentThread() == app->thread()) return fn();

  std::exception_ptr error;
  if constexpr (std::is_void_v<R>) {
    QMetaObject::invokeMethod(
        app,
        [&]() {
          try {
            fn();
          } catch (...) {
            error = std::current_exception();
          }
        },
        Qt::BlockingQueuedConnection);
    if (error) std::rethrow_exception(error);
  } else {
    std::optional<R> result;
    QMetaObject::invokeMethod(
        app,
        [&]() {
          try {
            result.emplace(fn());
          } catch (...) {
            error = std::current_exception();
          }
        },
        Qt::BlockingQueuedConnection);
    if (error) std::rethrow_exception(error);
    return std::move(*result);
  }
}

}  // namespace oaa

#endif  // OAA_MAINTHREAD_H
