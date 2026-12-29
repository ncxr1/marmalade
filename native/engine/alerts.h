// SPDX-License-Identifier: AGPL-3.0-or-later
// What to tell the user about when Marmalade isn't open.
#pragma once

#include <QList>
#include <QString>

#include "db.h"

struct Alert {
    QString title;
    QString text;
};

namespace Alerts {

/// The budgets that went over since it was last asked. Each limit is told about once a month.
QList<Alert> fresh(const Db &db);

}
