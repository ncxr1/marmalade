// SPDX-License-Identifier: AGPL-3.0-or-later
#include "box.h"

#include <QFile>

#include "helper.h"

using namespace Qt::StringLiterals;

bool Box::available()
{
    static const bool there = QFile::exists(QStringLiteral(MARMALADE_ROOT "/backend/wasi-python/python.wasm"));
    return there && Helper::available();
}

Box::Ran Box::run(const QString &code, const Stop &stop)
{
    const QJsonValue ran = Helper::ask(u"run"_s, {code}, stop);
    return {ran[u"output"].toString(), ran[u"ok"].toBool()};
}
