// SPDX-License-Identifier: AGPL-3.0-or-later
// The programs Marmalade starts beside itself: a local model's engine, and the Python helper. They all live on one
// thread that is always listening, so any other thread can ask about them.
#pragma once

#include <QMetaObject>
#include <QObject>
#include <atomic>
#include <exception>
#include <functional>
#include <optional>
#include <utility>

namespace Programs {
QObject *room();
/// Set when the app closes. Nothing is started after that.
inline std::atomic<bool> closing = false;
/// Does something on that thread and waits for it.
template<typename Work> auto there(Work work)
{
    using Gives = decltype(work());
    std::exception_ptr wrong;
    if constexpr (std::is_void_v<Gives>) {
        QMetaObject::invokeMethod(room(), [&] {
            try { // an exception can't pass through Qt's own loop
                work();
            } catch (...) {
                wrong = std::current_exception();
            }
        }, Qt::BlockingQueuedConnection);
        if (wrong)
            std::rethrow_exception(wrong);
    } else {
        std::optional<Gives> given;
        QMetaObject::invokeMethod(room(), [&] {
            try {
                given = work();
            } catch (...) {
                wrong = std::current_exception();
            }
        }, Qt::BlockingQueuedConnection);
        if (wrong)
            std::rethrow_exception(wrong);
        return std::move(*given);
    }
}
/// Does something on every item at the same time, a few at a time, and gives the results in the same order.
void together(qsizetype count, int most, const std::function<void(qsizetype)> &work);
}
