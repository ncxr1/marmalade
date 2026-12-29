// SPDX-License-Identifier: AGPL-3.0-or-later
// What only Android does.
#pragma once

#include <QColor>
#include <QString>

namespace Phone {

/// Removes the Python that the first version unpacked.
void tidy();

/// Copies a file to the phone's Downloads. Gives its address there, or nothing.
QString toDownloads(const QString &path, const QString &type);
bool open(const QString &place, const QString &type);

/// Colors the strips above and below the app.
void paintBars(const QColor &color, bool dark);

/// Whether the user hears about budgets that go over, with the app closed too. Turning it on may ask the user.
bool alerts();
void setAlerts(bool on);
/// Keeps those coming, at every start.
void keepAlerts();
/// What the app does when Android starts it only for those: it syncs, looks, tells and leaves.
int check(int argc, char **argv);

/// Goes back to the home screen and stays ready.
void putAway();

} // namespace Phone
