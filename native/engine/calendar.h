// SPDX-License-Identifier: AGPL-3.0-or-later
// This week's economic events and what is expected of them, from Forex Factory's public list.
#pragma once

#include <QList>
#include <QString>

struct Event {
    QString title, currency;
    QString at; // with its time zone
    QString impact; // High, Medium, Low or Holiday
    QString forecast, previous;
};

/// Throws a Problem when they can't be fetched.
QList<Event> eventsThisWeek();
