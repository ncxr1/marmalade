// SPDX-License-Identifier: AGPL-3.0-or-later
// Waiting for a turn at a service that only takes so many requests at once.
//
// That shows when it turns one down while others are under way. The rest then wait until one ends. Questions to a model
// and web searches at the same address share a line.
#pragma once

#include <QString>
#include <chrono>
#include <mutex>
#include <optional>

#include "http.h"

class Line {
public:
    static Line &at(const QString &address);
    void enter(const Stop &stop = {});
    /// Whether waiting for another to end may help.
    bool leave(bool turnedDown = false);

private:
    using Clock = std::chrono::steady_clock;
    bool goes();
    std::mutex m_lock;
    int m_going = 0, m_waiting = 0;
    std::optional<int> m_most;
    Clock::time_point m_settled; // when that number last changed
};

/// A turn at a line that ends by itself.
class Turnstile {
public:
    Turnstile(Line &line, const Stop &stop) : m_line(line) { m_line.enter(stop); }
    ~Turnstile() { leave(); }
    Turnstile(const Turnstile &) = delete;
    Turnstile &operator=(const Turnstile &) = delete;
    bool leave(bool turnedDown = false)
    {
        if (!m_inside)
            return false;
        m_inside = false;
        return m_line.leave(turnedDown);
    }

private:
    Line &m_line;
    bool m_inside = true;
};
