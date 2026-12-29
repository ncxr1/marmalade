// SPDX-License-Identifier: AGPL-3.0-or-later
#include "line.h"

#include <map>
#include <memory>

namespace {
constexpr double LOOK = 0.2; // seconds between looks at whether it is this one's turn
constexpr std::chrono::seconds ONE_MORE(15); // after a refusal, before it is tried whether another one fits
}

Line &Line::at(const QString &address)
{
    static std::mutex guard;
    static std::map<QString, std::unique_ptr<Line>> lines;
    const std::lock_guard lock(guard);
    auto &line = lines[address];
    if (!line)
        line = std::make_unique<Line>();
    return *line;
}

bool Line::goes()
{
    const std::lock_guard lock(m_lock);
    if (m_most && m_going >= *m_most) {
        if (Clock::now() - m_settled <= ONE_MORE)
            return false;
        ++*m_most;
        m_settled = Clock::now();
    }
    ++m_going;
    --m_waiting;
    return true;
}

void Line::enter(const Stop &stop)
{
    {
        const std::lock_guard lock(m_lock);
        ++m_waiting;
    }
    try {
        while (!goes())
            stop.wait(LOOK);
    } catch (...) {
        const std::lock_guard lock(m_lock);
        --m_waiting;
        throw;
    }
}

bool Line::leave(bool turnedDown)
{
    const std::lock_guard lock(m_lock);
    --m_going;
    if (turnedDown && m_going) {
        m_most = m_going;
        m_settled = Clock::now();
    } else if (!m_going && !m_waiting) {
        m_most.reset(); // it may take more another time
    }
    return m_going > 0;
}
