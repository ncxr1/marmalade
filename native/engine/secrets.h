// SPDX-License-Identifier: AGPL-3.0-or-later
// Where Marmalade keeps its secrets: the key to the data, the bank's address and the services' keys.
//
// They are in the system's keyring. On a phone they are in a file, locked with a key that Android keeps.
// MARMALADE_KEYRING=file keeps them in a plain private file, which is weaker, because the key then sits next to the
// data, so it is never chosen silently.
#pragma once

#include <QString>

namespace Secrets {
bool usesFile();
QString get(const QString &name); // null when it isn't there
void put(const QString &name, const QString &value);
void remove(const QString &name);
}
