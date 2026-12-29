// SPDX-License-Identifier: AGPL-3.0-or-later
#include "programs.h"

#include <QThread>
#include <atomic>
#include <mutex>
#include <thread>
#include <vector>

QObject *Programs::room()
{
    // Never taken apart: other threads may still be asking when the app closes.
    static QObject *room = [] {
        auto *thread = new QThread;
        auto *made = new QObject;
        made->moveToThread(thread);
        thread->start();
        return made;
    }();
    return room;
}

void Programs::together(qsizetype count, int most, const std::function<void(qsizetype)> &work)
{
    std::atomic<qsizetype> next = 0;
    std::exception_ptr wrong;
    std::mutex guard;
    const auto go = [&] {
        for (qsizetype at; (at = next++) < count;)
            try {
                work(at);
            } catch (...) {
                const std::lock_guard lock(guard);
                wrong = std::current_exception();
                next = count;
            }
    };
    std::vector<std::thread> workers;
    for (qsizetype at = 1; at < qMin(count, qsizetype(most)); ++at)
        workers.emplace_back(go);
    go();
    for (std::thread &worker : workers)
        worker.join();
    if (wrong)
        std::rethrow_exception(wrong);
}
