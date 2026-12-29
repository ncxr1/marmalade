// SPDX-License-Identifier: AGPL-3.0-or-later
// Web search: the model service's own, then services with a key, then Exa's free one.
#pragma once

#include <QJsonObject>
#include <QList>
#include <QSet>
#include <functional>

#include "http.h"
#include "problem.h"
#include "settings.h"
#include "wire.h"

namespace Web {

/// The web couldn't be searched or read. What it says is meant for the user.
struct Trouble : Problem {
    explicit Trouble(const QString &said, bool isBusy = false) : Problem{422, said}, busy(isBusy) {}
    bool busy; // the service takes no more searches for the moment
};

struct Found {
    QString title, url, text = {}, date = {};
};

struct Page {
    QString url, title, text;
};

struct Service {
    QString id, name;
    QString home; // where its questions go, which is also what its key is saved for
    std::function<QList<Found>(const Service &, const QString &, const Stop &)> search;
    std::function<Page(const Service &, const QString &, const Stop &)> read;
    QString key = {};
};

/// The ones that take a key, in the order they are used.
const QList<Service> &keyed();
/// What can be searched with right now, best first. When one can't answer, the next does.
QList<Service> services(const Settings &settings, const Target &target);
/// Throws Trouble if a key doesn't work.
void check(const Service &service);

std::pair<QList<Found>, QString> search(const QList<Service> &with, const QString &query, const Stop &stop);
/// A page as text, and the name of the service that read it.
std::pair<Page, QString> read(const QList<Service> &with, const QString &url, const Stop &stop);

/// A site's name for the screen.
QString site(const QString &url);
/// Every web address in a text, without the punctuation that follows it.
QSet<QString> links(const QString &text);
/// The links in an answer that no search, page or message had.
QStringList unknown(const QString &text, const QSet<QString> &seen);

/// Short names for very long addresses while a model works with them. It can't copy those without a slip, and may get
/// stuck in one.
class ShortLinks {
public:
    QString shorten(QString text);
    QString restore(QString text) const;

private:
    QMap<QString, QString> m_full;
};

} // namespace Web
