// SPDX-License-Identifier: AGPL-3.0-or-later
// The keys for engines, search and data services that ask for one.
//
// Each is kept with the address it was given for and is never sent to another one, so changing the address doesn't hand
// a key to somebody else, and changing it back finds the key again.
#pragma once

#include <QString>

namespace Keys {
/// A key as it was meant to be pasted. Throws a Problem, which never holds the key, if it can't be one.
QString tidy(const QString &key);
void save(const QString &url, const QString &key);
QString load(const QString &url); // empty when there is none
void remove(const QString &url);
}
