// SPDX-License-Identifier: AGPL-3.0-or-later
// How long things wait, in seconds, and which day it is. Only the checks change these.
#pragma once

#include <QDate>
#include <QList>

namespace Waits {
inline QList<double> model{1, 3, 6}; // between tries when a service says it is too busy
inline QList<double> search{2, 5, 10}; // and when every search service is
inline double sync = 5 * 60; // between two syncs, at the least
inline double query = 5; // for the longest question to the money tables
inline double minute = 60; // when counting how long an engine has been idle
inline QDate today = {}; // when it isn't really
}
