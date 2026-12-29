// SPDX-License-Identifier: AGPL-3.0-or-later
#include "simplefin.h"

#include <QDateTime>
#include <QHash>
#include <QJsonArray>
#include <QRegularExpression>
#include <QSet>
#include <QTimeZone>
#include <QUrlQuery>
#include <cmath>

#include "place.h"

using namespace Qt::StringLiterals;

namespace SimpleFin {
namespace {

constexpr int WINDOW = 45; // days, which SimpleFIN recommends; 90 is the most it allows
constexpr int FIRST_WINDOWS = 8; // about a year, if the bank has it

const QString MOVED = u"SimpleFIN has moved to a new address and this one no longer works. Make a new token on their website and connect with it."_s;
const QString UNREACHED = u"SimpleFIN could not be reached. Check your internet connection and try again."_s;

/// Text from outside, safe to show: one line, no control characters, no credentials.
QString clean(const QJsonValue &value, int limit = 200)
{
    static const QRegularExpression login(uR"([A-Za-z][A-Za-z0-9+.\-]*://[^/\s@]*@)"_s);
    const QString text = value.isString() ? value.toString() : value.isDouble() ? compact(value) : QString();
    QString line;
    for (const char32_t letter : text.toUcs4())
        line += QChar::isPrint(letter) ? QString::fromUcs4(&letter, 1) : u" "_s;
    return line.simplified().remove(login).left(limit);
}

bool isTrusted(const QUrl &url)
{
    const QString host = url.host().toLower();
    return url.scheme() == u"https" && (host == u"simplefin.org" || host.endsWith(u".simplefin.org"));
}

bool sentOn(const Http &reply)
{
    return reply.status >= 300 && reply.status < 400 && reply.headers.contains("location");
}

QJsonObject get(const QString &access, const QUrlQuery &query, const Stop &stop)
{
    QUrl url(access);
    if (!isTrusted(url) || url.userName().isEmpty())
        throw Trouble(u"The saved SimpleFIN connection is damaged. Connect again."_s);
    const QByteArray login = (url.userName(QUrl::FullyDecoded) + u':' + url.password(QUrl::FullyDecoded)).toUtf8().toBase64();
    QString path = url.path();
    while (path.endsWith(u'/'))
        path.chop(1);
    url.setUserInfo({});
    url.setPath(path + u"/accounts"_s);
    url.setQuery(query);
    const Http reply = Http::ask({.url = url, .headers = {{"Authorization", "Basic " + login}}, .patience = 60}, stop);
    if (!reply.reached())
        throw Trouble(UNREACHED);
    if (sentOn(reply))
        throw Trouble(MOVED);
    if (reply.status == 402)
        throw Trouble(u"Your SimpleFIN subscription needs a payment before it will sync."_s);
    if (reply.status == 401 || reply.status == 403)
        throw Trouble(u"SimpleFIN no longer accepts this connection. Disconnect, then connect with a new token."_s);
    if (reply.status != 200)
        throw Trouble(u"SimpleFIN had a problem (error %1)."_s.arg(reply.status));
    const QJsonValue body = readJson(QString::fromUtf8(reply.body));
    if (!body.isObject())
        throw Trouble(u"SimpleFIN sent back something that can't be read."_s);
    return body.toObject();
}

std::optional<double> amountOf(const QJsonValue &value)
{
    if (value.isDouble())
        return value.toDouble();
    bool good = false;
    const double number = value.toString().remove(u',').trimmed().toDouble(&good);
    return good && std::isfinite(number) ? std::optional(number) : std::nullopt;
}

QString dayOf(const QJsonValue &value)
{
    const double seconds = amountOf(value).value_or(0);
    if (seconds <= 0 || seconds > 1e11)
        return {};
    return QDateTime::fromSecsSinceEpoch(qint64(seconds), QTimeZone::UTC).date().toString(Qt::ISODate);
}

QString idOf(const QJsonValue &value)
{
    return value.isString() ? value.toString() : value.isDouble() ? compact(value) : QString();
}

/// Account numbers inside a name are cut to their last four digits.
QString mask(QString name)
{
    static const QRegularExpression number(uR"(\d+(\d{4}))"_s);
    return name.replace(number, uR"(••\1)"_s);
}

/// What one share cost. Brokerages send the basis either for the whole position or per share and SimpleFIN passes it on
/// as is, so it is read whichever way is plausible at today's price.
std::optional<double> costPerShare(double shares, std::optional<double> value, std::optional<double> basis, std::optional<double> boughtAt)
{
    if (boughtAt.value_or(0) > 0)
        return boughtAt;
    if (basis.value_or(0) <= 0)
        return std::nullopt;
    const double whole = *basis / shares, each = *basis;
    if (value.value_or(0) <= 0)
        return whole;
    const double price = *value / shares;
    const auto plausible = [price](double cost) { return cost >= price / 5 && cost <= price * 5; };
    return plausible(each) && !plausible(whole) ? each : whole;
}

std::optional<Holding> holding(const QJsonObject &raw)
{
    const QString symbol = clean(raw[u"symbol"], 20).toUpper();
    QString name = clean(raw[u"description"], 80);
    if (name.isEmpty())
        name = symbol;
    double shares = 0;
    for (const QString &field : {u"shares"_s, u"quantity"_s, u"units"_s})
        if ((shares = amountOf(raw[field]).value_or(0)) != 0)
            break;
    if (name.isEmpty() || shares <= 0)
        return std::nullopt;
    const std::optional<double> value = amountOf(raw[u"market_value"]);
    if (isCash(symbol, name))
        return Holding{symbol.isEmpty() ? u"CASH"_s : symbol, name, shares, value.value_or(0) != 0 ? value : shares, std::nullopt};
    return Holding{symbol, name, shares, value, costPerShare(shares, value, amountOf(raw[u"cost_basis"]), amountOf(raw[u"purchase_price"]))};
}

std::optional<Transaction> transaction(const QJsonObject &raw, const QString &today)
{
    const std::optional<double> amount = amountOf(raw[u"amount"]);
    const QString id = idOf(raw[u"id"]);
    if (!amount || id.isEmpty())
        return std::nullopt;
    // Days are read in UTC, as banks send them, so in the evening one can be tomorrow here.
    QString day = dayOf(raw[u"posted"]);
    if (day.isEmpty())
        day = dayOf(raw[u"transacted_at"]);
    if (day.isEmpty() || day > today)
        day = today;
    QString text = clean(raw[u"description"]);
    if (text.isEmpty())
        text = clean(raw[u"payee"]);
    const QJsonValue pending = raw[u"pending"];
    return Transaction{id, day, *amount, text.isEmpty() ? u"No description"_s : text, pending.toBool() || pending.toDouble() != 0};
}

QString first(std::initializer_list<QString> given)
{
    for (const QString &one : given)
        if (!one.isEmpty())
            return one;
    return {};
}

} // namespace

bool isCash(const QString &symbol, const QString &name)
{
    static const QSet<QString> symbols{u"US DOLLAR"_s, u"US DOLLARS"_s, u"USD"_s, u"CASH"_s, u"CORE"_s, u"$"_s, u"CUR:USD"_s};
    return symbols.contains(symbol.toUpper()) || symbols.contains(name.toUpper()) || name.contains(u"money market", Qt::CaseInsensitive);
}

QString claimUrl(const QString &token)
{
    const QString bad = u"That isn't a SimpleFIN setup token. Copy the whole token and try again."_s;
    static const QRegularExpression space(u"\\s+"_s);
    QByteArray squeezed = QString(token).remove(space).toLatin1().replace('-', '+').replace('_', '/');
    while (squeezed.endsWith('='))
        squeezed.chop(1);
    squeezed.append(QByteArray((4 - squeezed.size() % 4) % 4, '='));
    const auto decoded = QByteArray::fromBase64Encoding(squeezed, QByteArray::AbortOnBase64DecodingErrors);
    const QString address = decoded ? QString::fromUtf8(*decoded).trimmed() : QString();
    if (!address.contains(u"/claim/"))
        throw Trouble(bad);
    const QUrl url(address);
    if (!isTrusted(url) || url.authority().contains(u'@'))
        throw Trouble(u"That token doesn't point to SimpleFIN, so it was not used."_s);
    return address;
}

QString claim(const QString &token)
{
    const Http reply = Http::ask({.url = QUrl(claimUrl(token)), .method = "POST", .patience = 60});
    if (!reply.reached())
        throw Trouble(UNREACHED);
    if (sentOn(reply))
        throw Trouble(MOVED);
    if (reply.status == 403)
        throw Trouble(u"This token was already used or doesn't exist. If you didn't use it yourself, someone else may have: turn it off on the "
                      "SimpleFIN website and make a new one."_s);
    if (reply.status != 200)
        throw Trouble(u"SimpleFIN refused the token (error %1)."_s.arg(reply.status));
    const QString access = QString::fromUtf8(reply.body).trimmed();
    const QUrl url(access);
    if (!isTrusted(url) || url.userName().isEmpty() || !url.userInfo().contains(u':'))
        throw Trouble(u"SimpleFIN sent back something unexpected. Try a new token."_s);
    return access;
}

Answer read(const QJsonObject &body, const QDate &today)
{
    const QString day = today.toString(Qt::ISODate);
    QHash<QString, QString> names;
    for (const QJsonValue &one : body[u"connections"].toArray())
        names[idOf(one[u"conn_id"])] = first({clean(one[u"org_name"], 60), clean(one[u"name"], 60), clean(one[u"org_url"], 60)});
    Answer answer;
    for (const QJsonValue &one : body[u"accounts"].toArray()) {
        const QJsonObject raw = one.toObject();
        const std::optional<double> balance = amountOf(raw[u"balance"]);
        const QString id = idOf(raw[u"id"]);
        if (!balance || id.isEmpty())
            continue;
        const QJsonValue org = raw[u"org"];
        QString currency = clean(raw[u"currency"], 60);
        if (currency.isEmpty())
            currency = u"USD"_s;
        const QString when = dayOf(raw[u"balance-date"]);
        Account account{id,
                        first({names.value(idOf(raw[u"conn_id"])), clean(org[u"name"], 60), clean(org[u"domain"], 60), u"Bank"_s}),
                        first({mask(clean(raw[u"name"], 80)), u"Account"_s}),
                        currency.size() == 3 ? currency.toUpper() : currency,
                        *balance,
                        amountOf(raw[u"available-balance"]),
                        when.isEmpty() || when > day ? day : when,
                        {},
                        {}};
        for (const QJsonValue &item : raw[u"transactions"].toArray())
            if (const auto found = transaction(item.toObject(), day))
                account.transactions << *found;
        for (const QJsonValue &item : raw[u"holdings"].toArray())
            if (const auto found = holding(item.toObject()))
                account.holdings << *found;
        answer.accounts << account;
    }
    for (const QJsonValue &error : body[u"errlist"].toArray())
        answer.notices << clean(error[u"msg"]);
    if (answer.notices.isEmpty())
        for (const QJsonValue &error : body[u"errors"].toArray())
            answer.notices << clean(error);
    answer.notices.removeAll(QString());
    answer.notices.removeDuplicates();
    return answer;
}

std::pair<Answer, int> fetch(const QString &access, const QDate &since, const QDate &today, const Stop &stop)
{
    const QDate tomorrow = today.addDays(1), oldest = since.isValid() ? since : tomorrow.addDays(-WINDOW * FIRST_WINDOWS);
    const auto seconds = [](const QDate &day) { return QString::number(day.startOfDay(QTimeZone::UTC).toSecsSinceEpoch()); };
    Answer all;
    int requests = 0, empty = 0;
    for (QDate end = tomorrow; end > oldest && requests < FIRST_WINDOWS + 1;) {
        const QDate start = qMax(oldest, end.addDays(-WINDOW));
        const QUrlQuery query{{u"version"_s, u"2"_s}, {u"pending"_s, u"1"_s}, {u"start-date"_s, seconds(start)}, {u"end-date"_s, seconds(end)}};
        Answer answer;
        try {
            answer = read(get(access, query, stop), today);
        } catch (const Trouble &) {
            if (all.accounts.isEmpty())
                throw;
            break; // the newest part arrived; older history can come with a later sync
        }
        ++requests;
        qsizetype found = 0;
        for (const Account &account : std::as_const(answer.accounts)) {
            found += account.transactions.size();
            const auto known = std::ranges::find(all.accounts, account.id, &Account::id);
            if (known == all.accounts.end()) {
                all.accounts << account;
                continue;
            }
            QSet<QString> ids;
            for (const Transaction &one : std::as_const(known->transactions))
                ids << one.id;
            for (const Transaction &one : account.transactions)
                if (!ids.contains(one.id))
                    known->transactions << one;
        }
        if (requests == 1)
            all.notices = answer.notices; // about now; older windows only repeat them or complain
        empty = found ? 0 : empty + 1;
        if (empty == 2 && !since.isValid())
            break; // the bank has nothing older
        end = start;
        if (end > oldest)
            stop.wait(0.2);
    }
    return {all, requests};
}

} // namespace SimpleFin
