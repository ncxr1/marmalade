// SPDX-License-Identifier: AGPL-3.0-or-later
// The system's own place for secrets: the Secret Service on Linux and the Credential Manager on Windows. Entries are
// kept the way Python's keyring library does, which Marmalade used before.
#pragma once

#include <QString>

namespace Keyring {
QString get(const QString &name); // null when it isn't there
void put(const QString &name, const QString &value);
void remove(const QString &name);
}
