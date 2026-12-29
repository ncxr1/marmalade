// SPDX-License-Identifier: AGPL-3.0-or-later
// Asking the internet for something and waiting for it. For threads that may wait, so never the one with the screen.
#pragma once

#include <QByteArray>
#include <QHash>
#include <QUrl>
#include <atomic>
#include <functional>
#include <memory>

/// Shared by everything that works on one answer, so all of it ends when the user stops it.
class Stop {
public:
    void now() const { *m_on = true; }
    bool asked() const { return *m_on; }
    /// Waits, or throws Stopped.
    void wait(double seconds) const;
    void check() const;

private:
    std::shared_ptr<std::atomic<bool>> m_on = std::make_shared<std::atomic<bool>>(false);
};

struct Http {
    using Headers = QHash<QByteArray, QByteArray>;

    int status = 0; // 0: it couldn't be reached
    Headers headers; // by their name in lower case
    QByteArray body;
    QUrl url; // where it ended up, if it was sent on

    bool reached() const { return status != 0; }

    struct Ask {
        QUrl url;
        QByteArray method = "GET";
        Headers headers = {};
        QByteArray body = {};
        double patience = 30; // seconds without a sign of life
        bool follow = false; // go along when it is sent on to another address
        qsizetype most = 64 * 1024 * 1024; // bytes, after which it is left at that
        /// Asked before anything is read, and before going along to another address.
        std::function<bool(const QUrl &)> allowed = {};
        /// Given the answer bit by bit when it came with status 200. False: that was enough.
        std::function<bool(const QByteArray &)> piece = {};
    };
    static Http ask(const Ask &ask, const Stop &stop = {});
    /// For the checks, which have a pretend internet: where to ask instead.
    static inline std::function<QUrl(const QUrl &)> elsewhere = {};
};
