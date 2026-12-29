// SPDX-License-Identifier: AGPL-3.0-or-later
#include "websearch.h"

#include <QCryptographicHash>
#include <QJsonArray>
#include <QJsonDocument>
#include <QMutex>
#include <QRegularExpression>
#include <QUrlQuery>
#include <chrono>
#include <future>

#include "keys.h"
#include "line.h"
#include "place.h"
#include "waits.h"

using namespace Qt::StringLiterals;
using Clock = std::chrono::steady_clock;

namespace Web {
namespace {

constexpr int RESULTS = 6;
constexpr int LONGEST_LINK = 200; // characters; a longer one gets a short name for the model
constexpr int LONGEST_PAGE = 40000;
constexpr int KEPT = 20; // pages read lately

Trouble refused(const Service &service, int status)
{
    if (status == 401 || status == 403)
        return Trouble(u"%1 didn't accept the key."_s.arg(service.name));
    if (status == 402 || status == 432 || status == 433)
        return Trouble(u"%1 says what your plan includes is used up."_s.arg(service.name));
    if (status == 429)
        return Trouble(u"%1 says there are too many searches right now."_s.arg(service.name), true);
    return Trouble(u"%1 answered with an error (%2)."_s.arg(service.name).arg(status));
}

/// One request to a service. Throws Trouble for anything but a good answer.
QByteArray ask(const Service &service, const Stop &stop, const QString &url, Http::Headers headers, const QJsonObject &body = {},
               double seconds = 20)
{
    Http::Ask question{.url = QUrl(url), .headers = std::move(headers), .patience = seconds};
    if (!body.isEmpty()) {
        question.method = "POST";
        question.body = QJsonDocument(body).toJson(QJsonDocument::Compact);
        question.headers["Content-Type"] = "application/json";
    }
    Line &line = Line::at(service.home);
    while (true) {
        Turnstile turn(line, stop);
        const Http reply = Http::ask(question, stop);
        const bool turnedDown = reply.status == 429;
        const bool others = turn.leave(turnedDown);
        if (!reply.reached())
            throw Trouble(u"%1 couldn't be reached."_s.arg(service.name));
        if (reply.status == 200)
            return reply.body;
        if (!(turnedDown && others))
            throw refused(service, reply.status);
    }
}

QJsonObject asJson(const Service &service, const QByteArray &reply)
{
    const QJsonValue read = readJson(QString::fromUtf8(reply));
    if (read.isUndefined())
        throw Trouble(u"%1 gave an answer that can't be read."_s.arg(service.name));
    return read.toObject();
}

Trouble nothingThere(const Service &service, const QString &url)
{
    return Trouble(u"%1 couldn't read %2."_s.arg(service.name, url));
}

Http::Headers bearer(const Service &service)
{
    return {{"Authorization", "Bearer " + service.key.toUtf8()}};
}

/// The results in an answer, by what the service calls the text and the date.
QList<Found> results(const QJsonObject &answer, const QString &text, const QString &date = {})
{
    QList<Found> found;
    for (const QJsonValue &one : answer[u"results"].toArray())
        if (one.isObject() && found.size() < RESULTS)
            found << Found{one[u"title"].toString(), one[u"url"].toString(), one[text].toString(),
                           date.isEmpty() ? QString() : one[date].toString()};
    return found;
}

// --- The search that comes with a model ---

QList<Found> ownSearch(const Service &service, const QString &query, const Stop &stop)
{
    return results(asJson(service, ask(service, stop, service.home + u"/tools/web_search"_s, bearer(service),
                                       {{u"query"_s, query}, {u"num_results"_s, RESULTS}})),
                   u"snippet"_s);
}

Page ownRead(const Service &service, const QString &url, const Stop &stop)
{
    const QJsonValue page = asJson(service, ask(service, stop, service.home + u"/tools/web_fetch"_s, bearer(service),
                                                {{u"url"_s, url}, {u"max_chars"_s, LONGEST_PAGE}}))[u"page"];
    const QString text = page[u"markdown"].toString();
    if (text.trimmed().isEmpty())
        throw nothingThere(service, url);
    return {url, page[u"title"].toString(), text};
}

/// Whether the service that runs the model can also search the web. It is asked with an empty search, which costs
/// nothing: one that can search says what is missing.
bool comesWith(const Target &target)
{
    static QMutex guard;
    static QHash<QString, std::pair<bool, Clock::time_point>> offers; // and until when each answer counts
    const QString name = target.url + u'\n' + target.model + u'\n' + target.key;
    {
        const QMutexLocker lock(&guard);
        if (const auto known = offers.constFind(name); known != offers.cend() && Clock::now() < known->second)
            return known->first;
    }
    Http::Ask question{.url = QUrl(target.url + u"/tools/web_search"_s), .method = "POST", .headers = target.headers(), .body = "{}", .patience = 6};
    question.headers["Content-Type"] = "application/json";
    const Http reply = Http::ask(question);
    const bool able = (reply.status == 400 || reply.status == 422) && reply.body.contains("query");
    const auto lasts = reply.reached() ? std::chrono::seconds(24 * 3600) : std::chrono::seconds(60);
    const QMutexLocker lock(&guard);
    offers[name] = {able, Clock::now() + lasts};
    return able;
}

// --- TinyFish ---

QList<Found> tinyfishSearch(const Service &service, const QString &query, const Stop &stop)
{
    QUrl url(service.home);
    url.setPath(u"/"_s);
    url.setQuery(u"query="_s + QString::fromLatin1(QUrl::toPercentEncoding(query)));
    return results(asJson(service, ask(service, stop, url.toString(QUrl::FullyEncoded), {{"X-API-Key", service.key.toUtf8()}})), u"snippet"_s, u"date"_s);
}

Page tinyfishRead(const Service &service, const QString &url, const Stop &stop)
{
    const QJsonObject answer = asJson(service, ask(service, stop, u"https://api.fetch.tinyfish.ai"_s, {{"X-API-Key", service.key.toUtf8()}},
                                                   {{u"urls"_s, QJsonArray{url}}, {u"format"_s, u"markdown"_s}}, 90));
    for (const QJsonValue &one : answer[u"results"].toArray())
        if (const QString text = one[u"text"].toString().trimmed(); !text.isEmpty())
            return {url, one[u"title"].toString(), text};
    throw nothingThere(service, url);
}

// --- Tavily ---

QList<Found> tavilySearch(const Service &service, const QString &query, const Stop &stop)
{
    return results(asJson(service, ask(service, stop, service.home + u"/search"_s, bearer(service),
                                       {{u"query"_s, query}, {u"max_results"_s, RESULTS}})),
                   u"content"_s, u"published_date"_s);
}

Page tavilyRead(const Service &service, const QString &url, const Stop &stop)
{
    const QJsonObject answer = asJson(service, ask(service, stop, service.home + u"/extract"_s, bearer(service), {{u"urls"_s, QJsonArray{url}}}));
    for (const QJsonValue &one : answer[u"results"].toArray())
        if (const QString text = one[u"raw_content"].toString().trimmed(); !text.isEmpty())
            return {url, {}, text};
    throw nothingThere(service, url);
}

// --- Exa, which answers with or without a key ---

QString exa(const Service &service, const Stop &stop, const QString &tool, const QJsonObject &arguments)
{
    Http::Headers headers{{"Accept", "application/json, text/event-stream"}};
    if (!service.key.isEmpty())
        headers["x-api-key"] = service.key.toUtf8();
    const QString reply = QString::fromUtf8(ask(service, stop, service.home + u"/mcp"_s, headers,
                                                {{u"jsonrpc"_s, u"2.0"_s},
                                                 {u"id"_s, 1},
                                                 {u"method"_s, u"tools/call"_s},
                                                 {u"params"_s, QJsonObject{{u"name"_s, tool}, {u"arguments"_s, arguments}}}}));
    QString last;
    for (const QString &line : reply.split(u'\n'))
        if (line.startsWith(u"data:"))
            last = line.mid(5).trimmed();
    const QJsonValue result = readJson(last.isEmpty() ? reply : last)[u"result"];
    if (!result[u"content"].isArray())
        throw Trouble(u"%1 gave an answer that can't be read."_s.arg(service.name));
    QStringList parts;
    for (const QJsonValue &part : result[u"content"].toArray())
        if (part.isObject())
            parts << part[u"text"].toString();
    const QString text = parts.join(u'\n');
    static const QRegularExpression failed(uR"(^[\w ]*error \(\d{3}\))"_s), code(uR"(\b([45]\d\d)\b)"_s);
    if (result[u"isError"].toBool() || failed.match(text).hasMatch()) {
        const auto status = code.match(text);
        if (!status.hasMatch())
            throw Trouble(u"%1 couldn't do that."_s.arg(service.name));
        throw refused(service, status.captured(1).toInt());
    }
    return text;
}

QString lineOf(const QString &block, const QString &name)
{
    const QRegularExpression pattern(u"^%1: (.*)$"_s.arg(name), QRegularExpression::MultilineOption);
    const QString value = pattern.match(block).captured(1).trimmed();
    return value == u"N/A" ? QString() : value;
}

QList<Found> exaSearch(const Service &service, const QString &query, const Stop &stop)
{
    static const QRegularExpression between(uR"(\n+---\n+(?=Title: ))"_s);
    const QString text = exa(service, stop, u"web_search_exa"_s, {{u"query"_s, query}, {u"objective"_s, query}, {u"numResults"_s, RESULTS}});
    QList<Found> found;
    for (const QString &block : text.split(between)) {
        const QString mark = u"\nHighlights:\n"_s;
        const qsizetype at = block.indexOf(mark);
        const QString head = at < 0 ? block : block.left(at);
        if (const QString url = lineOf(head, u"URL"_s); !url.isEmpty())
            found << Found{lineOf(head, u"Title"_s), url, at < 0 ? QString() : block.mid(at + mark.size()), lineOf(head, u"Published"_s).left(10)};
    }
    return found;
}

Page exaRead(const Service &service, const QString &url, const Stop &stop)
{
    static const QRegularExpression ending(uR"(\n*\[Showing characters [^\]]*\]?\s*$)"_s), heading(uR"(^# (.*)\nURL: .*\n*)"_s);
    QString text = exa(service, stop, u"web_fetch_exa"_s, {{u"urls"_s, QJsonArray{url}}, {u"maxCharacters"_s, LONGEST_PAGE}});
    text = text.remove(ending).trimmed();
    const auto head = heading.match(text);
    if (head.hasMatch())
        text = text.mid(head.capturedEnd());
    if (text.isEmpty())
        throw nothingThere(service, url);
    return {url, head.captured(1), text};
}

// --- Addresses ---

QString hostOf(const QString &url)
{
    return QUrl(url).host();
}

bool isGoogle(const QString &url)
{
    return (u'.' + hostOf(url)).endsWith(u".google.com");
}

bool isWeb(const QString &url)
{
    return url.startsWith(u"https://") || url.startsWith(u"http://");
}

/// Where a link that goes through Google leads. Those are too long for a model to copy without a slip. Google is only
/// asked when the link itself doesn't say.
QString realAddress(const QString &url)
{
    const QUrl parts(url);
    if (!isGoogle(url) || (parts.path() != u"/goto" && parts.path() != u"/url"))
        return url;
    for (const QString &name : {u"url"_s, u"q"_s})
        for (const QString &value : QUrlQuery(parts).allQueryItemValues(name, QUrl::FullyDecoded))
            if (isWeb(value))
                return value;
    const QString leads = QString::fromUtf8(Http::ask({.url = parts, .patience = 6}).headers.value("location"));
    return isWeb(leads) && !isGoogle(leads) ? leads : url;
}

/// An address without what doesn't change where it leads.
QString same(const QString &url)
{
    static const QRegularExpression start(uR"(^https?://(www\.)?)"_s);
    QString bare = url.section(u'#', 0, 0).remove(start);
    while (bare.endsWith(u'/'))
        bare.chop(1);
    return bare;
}

template<typename T>
std::pair<T, QString> firstAnswer(QList<Service> with, const std::function<T(const Service &)> &job, const std::function<bool(const T &)> &empty,
                                  const QString &nothing, const Stop &stop)
{
    QList<std::pair<QString, QString>> problems; // by service, in the order they came up
    for (qsizetype turn = 0;; ++turn) {
        QList<Service> busy;
        for (const Service &service : std::as_const(with)) {
            try {
                const T answer = job(service);
                if (!empty(answer))
                    return {answer, service.name};
            } catch (const Trouble &trouble) {
                const auto known = std::ranges::find(problems, service.name, &std::pair<QString, QString>::first);
                if (known == problems.end())
                    problems << std::pair{service.name, trouble.said};
                else
                    known->second = trouble.said;
                if (trouble.busy)
                    busy << service;
            }
        }
        if (turn >= Waits::search.size() || busy.isEmpty())
            break;
        with = busy; // the others already gave their answer
        stop.wait(Waits::search[turn]);
    }
    QStringList said;
    for (const auto &problem : std::as_const(problems))
        said << problem.second;
    throw Trouble(said.isEmpty() ? nothing : said.join(u' '));
}

const Service &exaService()
{
    static const Service exa{u"exa"_s, u"Exa"_s, u"https://mcp.exa.ai"_s, exaSearch, exaRead};
    return exa;
}

} // namespace

const QList<Service> &keyed()
{
    static const QList<Service> all{
        {u"tinyfish"_s, u"TinyFish"_s, u"https://api.search.tinyfish.ai"_s, tinyfishSearch, tinyfishRead},
        exaService(),
        {u"tavily"_s, u"Tavily"_s, u"https://api.tavily.com"_s, tavilySearch, tavilyRead},
    };
    return all;
}

QList<Service> services(const Settings &settings, const Target &target)
{
    if (!settings.on(u"web_search"))
        return {};
    QList<Service> found;
    if (settings.outside() && !isLocal(target.url) && !target.key.isEmpty() && comesWith(target)) {
        const QString host = hostOf(target.url);
        found << Service{u"own"_s, host.isEmpty() ? target.url : host, target.url, ownSearch, ownRead, target.key};
    }
    for (Service service : keyed())
        if (service.key = Keys::load(service.home); !service.key.isEmpty())
            found << service;
    Service free = exaService();
    free.id = u"free"_s;
    free.name = u"Exa (no key)"_s;
    found << free;
    QList<Service> chosen;
    for (const Service &service : std::as_const(found))
        if (service.id == settings.text(u"search_service"))
            chosen << service;
    return chosen.isEmpty() ? found : chosen; // a choice whose key was taken away again falls back to what there is
}

void check(const Service &service)
{
    if (service.id == u"tavily") // it has a question that costs nothing
        ask(service, {}, service.home + u"/usage"_s, bearer(service));
    else
        service.search(service, u"Bank of Canada"_s, {});
}

std::pair<QList<Found>, QString> search(const QList<Service> &with, const QString &query, const Stop &stop)
{
    return firstAnswer<QList<Found>>(
        with,
        [&](const Service &service) {
            const QList<Found> listed = service.search(service, query, stop);
            std::vector<std::future<QString>> addresses;
            for (const Found &one : listed)
                addresses.push_back(std::async(isGoogle(one.url) ? std::launch::async : std::launch::deferred, realAddress, one.url));
            QList<Found> found;
            for (size_t at = 0; at < addresses.size(); ++at) {
                Found one = listed[qsizetype(at)];
                one.url = addresses[at].get();
                if (isWeb(one.url))
                    found << one;
            }
            return found;
        },
        [](const QList<Found> &found) { return found.isEmpty(); }, u"Nothing was found. Try other words."_s, stop);
}

std::pair<Page, QString> read(const QList<Service> &with, const QString &url, const Stop &stop)
{
    static QMutex guard;
    static QList<std::pair<Page, QString>> pages; // read lately, and by which service
    {
        const QMutexLocker lock(&guard);
        for (const auto &known : std::as_const(pages))
            if (known.first.url == url)
                return known;
    }
    auto answer = firstAnswer<Page>(
        with, [&](const Service &service) { return service.read(service, url, stop); }, [](const Page &) { return false; },
        u"%1 couldn't be read."_s.arg(url), stop);
    static const QRegularExpression picture(uR"(!\[[^\]]*\]\([^)]*\))"_s), gaps(u"\\n{3,}"_s);
    answer.first.text = answer.first.text.remove(picture).replace(gaps, u"\n\n"_s).trimmed();
    const QMutexLocker lock(&guard);
    pages << answer;
    if (pages.size() > KEPT)
        pages.removeFirst();
    return answer;
}

QString site(const QString &url)
{
    QString host = hostOf(url);
    if (host.isEmpty())
        host = url;
    return host.startsWith(u"www.") ? host.mid(4) : host;
}

QSet<QString> links(const QString &text)
{
    static const QRegularExpression link(uR"(https?://[^\s<>"'`|\\^{}]+)"_s, QRegularExpression::UseUnicodePropertiesOption);
    static const QString after = u".,;:!?*_"_s;
    const auto bare = [](QString &url) {
        while (!url.isEmpty() && after.contains(url.back()))
            url.chop(1);
    };
    QSet<QString> found;
    for (const auto &match : link.globalMatch(text)) {
        QString url = match.captured();
        bare(url);
        while (!url.isEmpty() && (url.back() == u')' || url.back() == u']')
               && url.count(url.back()) > url.count(url.back() == u')' ? u'(' : u'[')) {
            url.chop(1);
            bare(url);
        }
        found << url;
    }
    return found;
}

QStringList unknown(const QString &text, const QSet<QString> &seen)
{
    static const QRegularExpression code(u"```.*?```|`[^`]*`"_s, QRegularExpression::DotMatchesEverythingOption);
    QSet<QString> known;
    for (const QString &url : seen)
        known << same(url);
    QStringList found;
    for (const QString &url : links(QString(text).replace(code, u" "_s)))
        if (!known.contains(same(url)))
            found << url;
    found.sort();
    return found;
}

QString ShortLinks::shorten(QString text)
{
    QStringList all = links(text).values();
    std::ranges::sort(all, [](const QString &a, const QString &b) { return a.size() > b.size(); });
    for (const QString &url : std::as_const(all)) {
        if (url.size() <= LONGEST_LINK)
            break;
        const QString hash = QString::fromLatin1(QCryptographicHash::hash(url.toUtf8(), QCryptographicHash::Sha256).toHex().left(8));
        const QString brief = url.section(u'/', 0, 2) + u'/' + hash;
        m_full[brief] = url;
        text.replace(url, brief);
    }
    return text;
}

QString ShortLinks::restore(QString text) const
{
    for (auto one = m_full.begin(); one != m_full.end(); ++one)
        text.replace(one.key(), one.value());
    return text;
}

} // namespace Web
