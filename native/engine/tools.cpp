// SPDX-License-Identifier: AGPL-3.0-or-later
#include "tools.h"

#include <QRegularExpression>
#include <algorithm>
#include <cmath>

#include "calc.h"
#include "categories.h"
#include "files.h"
#include "insights.h"
#include "library.h"
#include "market_tools.h"
#include "place.h"
#include "query.h"
#include "store.h"
#include "toolkit.h"
#include "worth.h"

using namespace Qt::StringLiterals;
using Insights::money;
using namespace Toolkit;

namespace {

constexpr int QUESTIONS = 8; // that can be researched at once

// --- The user's own accounts ---

void needAccounts(const Db &db)
{
    if (Accounts::list(db, false).isEmpty())
        wrong(u"There are no accounts yet. The user can connect a bank on the Money page."_s);
}

Result overview(const QJsonObject &, Setup &setup)
{
    const Db db = Db::open();
    needAccounts(db);
    const Insights::Totals totals = Insights::totals(db, setup.abilities.marketData);
    const auto amount = [&totals](double value) { return money(value, totals.currency); };
    QStringList lines{u"Net worth: %1 = cash %2 + investments %3 - owed %4"_s.arg(amount(totals.netWorth), amount(totals.cash), amount(totals.invested),
                                                                                  amount(totals.owed)),
                      u"Accounts:"_s};
    Table table{{u"Account"_s, u"Bank"_s, u"Type"_s, u"Balance"_s}, {}};
    for (const Account &account : Worth::accounts(db, setup.abilities.marketData, false)) {
        lines << u"- %1 (%2, %3): %4"_s.arg(account.name, account.institution, account.kind, money(account.balance, account.currency));
        table.rows << QVariantList{account.name, account.institution, account.kind, account.balance};
    }
    if (const auto months = Insights::months(db, 1); !months.isEmpty())
        lines << u"This month so far: income %1, spending %2"_s.arg(amount(months.last().income), amount(months.last().spending));
    if (const Insights::Pace pace = Insights::pace(db); pace.comparable)
        lines << u"Spending by this day last month: %1; all of last month: %2"_s.arg(amount(pace.lastMonthSameDay), amount(pace.lastMonth));
    for (const Insights::Budget &budget : Insights::budgets(db))
        lines << u"Budget %1: %2 of %3 spent"_s.arg(budget.category, amount(budget.spent), amount(budget.monthly));
    for (const QJsonValue &notice : Insights::notices(db))
        lines << u"Notice: "_s + notice[u"text"].toString();
    return {lines.join(u'\n'), tableView(u"Accounts"_s, table, {u"text"_s, u"text"_s, u"text"_s, u"money"_s})};
}

QString monthName(const QString &month)
{
    const QDate day = QDate::fromString(month + u"-01"_s, Qt::ISODate);
    return QLocale::c().standaloneMonthName(day.month(), QLocale::ShortFormat) + u' ' + QString::number(day.year());
}

double sumOf(const QList<Insights::Month> &months, auto what)
{
    double sum = 0;
    for (const Insights::Month &month : months)
        sum += std::invoke(what, month);
    return sum;
}

Result spending(const QJsonObject &args, Setup &)
{
    int count = numberOf(args, u"months"_s, 6, 1, 24);
    QString category = textOf(args[u"category"]).trimmed();
    if (!category.isEmpty()) {
        const QStringList &all = Categories::all();
        const auto match = std::ranges::find_if(all, [&](const QString &one) { return one.compare(category, Qt::CaseInsensitive) == 0; });
        if (match == all.end())
            wrong(u"No such category. There are: %1."_s.arg(all.join(u", ")));
        category = *match;
    }
    const QString wanted = textOf(args[u"month"]).trimmed();
    QDate last = Accounts::today();
    if (!wanted.isEmpty()) {
        const QDate first = QDate::fromString(wanted + u"-01"_s, Qt::ISODate);
        if (!first.isValid())
            wrong(u"Give the month as YYYY-MM."_s);
        last = qMin(Insights::monthEnd(first), last);
        count = 1;
    }
    const Db db = Db::open();
    needAccounts(db);
    QList<Insights::Month> found = Insights::months(db, count, last);
    const QString currency = Insights::totals(db).currency;
    const auto amount = [&currency](double value) { return money(value, currency); };
    if (!wanted.isEmpty())
        found.removeIf([&wanted](const Insights::Month &month) { return month.month != wanted; });
    if (found.isEmpty())
        wrong(u"There are no transactions %1."_s.arg(wanted.isEmpty() ? u"yet"_s : u"for "_s + wanted));

    QStringList names, notes, lines;
    QList<Insights::Month> whole;
    for (const Insights::Month &month : std::as_const(found)) {
        names << monthName(month.month);
        notes << (month.partial ? u" (incomplete)"_s : QString());
        if (!month.partial)
            whole << month;
    }
    const double full = double(whole.size());
    QList<Series> series;
    QString chart = u"stacked"_s;
    if (!category.isEmpty()) {
        const auto spent = [&category](const Insights::Month &month) { return month.spent(category); };
        Series line{category, {}};
        lines << category + u" by month:"_s;
        for (qsizetype at = 0; at < found.size(); ++at) {
            line.values << spent(found[at]);
            lines << u"%1%2: %3"_s.arg(names[at], notes[at], amount(line.values.last()));
        }
        if (whole.size() > 1)
            lines << u"Average of the %1 full months: %2"_s.arg(whole.size()).arg(amount(sumOf(whole, spent) / full));
        series << line;
        chart = u"bar"_s;
    } else {
        lines << u"Month | income | spending | spending by category"_s;
        QList<std::pair<QString, double>> totals;
        for (qsizetype at = 0; at < found.size(); ++at) {
            QStringList top;
            for (const auto &[name, value] : std::as_const(found[at].categories)) {
                top << name + u' ' + amount(value);
                const auto known = std::ranges::find(totals, name, &std::pair<QString, double>::first);
                if (known == totals.end())
                    totals << std::pair{name, value};
                else
                    known->second += value;
            }
            lines << QStringList{names[at] + notes[at], amount(found[at].income), amount(found[at].spending), top.join(u", ")}.join(u" | ");
        }
        std::ranges::stable_sort(totals, std::greater(), &std::pair<QString, double>::second);
        // A sum over several months is easily taken for one of them, so it says what it is.
        if (found.size() > 1) {
            QStringList each;
            for (const auto &[name, value] : std::as_const(totals))
                each << name + u' ' + amount(value);
            lines << u"%1 months added together, %2 to %3 (not any one month): income %4, spending %5; %6"_s.arg(
                QString::number(found.size()), names.first(), names.last(), amount(sumOf(found, &Insights::Month::income)),
                amount(sumOf(found, &Insights::Month::spending)), each.join(u", "));
        }
        if (whole.size() > 1) {
            const double income = sumOf(whole, &Insights::Month::income) / full, spent = sumOf(whole, &Insights::Month::spending) / full;
            lines << u"Average of the %1 full months: income %2, spending %3, left over %4"_s.arg(QString::number(whole.size()), amount(income),
                                                                                                  amount(spent), amount(income - spent));
        }
        for (qsizetype at = 0; at < totals.size(); ++at) {
            if (at == 6)
                series << Series{u"Everything else"_s, QList<double>(found.size(), 0)};
            if (at < 6)
                series << Series{totals[at].first, {}};
            for (qsizetype month = 0; month < found.size(); ++month) {
                const double value = found[month].spent(totals[at].first);
                if (at < 6)
                    series.last().values << value;
                else
                    series.last().values[month] = Insights::cents(series.last().values[month] + value);
            }
        }
    }
    QString title = (category.isEmpty() ? u"Spending"_s : category) + u" by month"_s;
    if (found.size() == 1 && category.isEmpty()) {
        title = u"Spending in "_s + names.first();
        chart = u"bar"_s;
        names.clear();
        series = {{u"Spent"_s, {}}};
        for (const auto &[name, value] : std::as_const(found.first().categories)) {
            names << name;
            series.first().values << value;
        }
    }
    return {lines.join(u'\n'), chartView(chart, title, names, series)};
}

Result recurring(const QJsonObject &, Setup &)
{
    const Db db = Db::open();
    needAccounts(db);
    const QList<Insights::Recurring> found = Insights::recurring(db);
    const QString currency = Insights::totals(db).currency;
    if (found.isEmpty())
        return {u"No regular bills or subscriptions found in the saved transactions."_s};
    Table table{{u"Merchant"_s, u"Category"_s, u"How often"_s, u"Amount"_s, u"Per month"_s, u"Next expected"_s}, {}};
    double total = 0;
    QString rises;
    for (const Insights::Recurring &one : found) {
        const QString often = one.quiet ? u"looks stopped, last paid %1, not in the total"_s.arg(one.last.toString(Qt::ISODate))
            : one.cadence == u"once"    ? u"once so far"_s
                                        : one.cadence;
        table.rows << QVariantList{one.merchant, one.category, often, one.amount, one.monthly, one.next.toString(Qt::ISODate)};
        total += one.monthly;
        if (one.was)
            rises += u"\n%1 went up from %2"_s.arg(one.merchant, money(*one.was, currency));
    }
    return {tableText(table, 60) + u"\nTotal per month: "_s + money(total, currency)
                + u"\nAmount is what the user's Recurring page shows. Per month is that amount, converted for how often it is paid."_s + rises,
            tableView(u"Bills and subscriptions"_s, table, {u"text"_s, u"text"_s, u"text"_s, u"money"_s, u"money"_s, u"text"_s})};
}

Result look(const QJsonObject &args, Setup &setup)
{
    const QString sql = textOf(args[u"sql"]);
    if (sql.trimmed().isEmpty())
        wrong(u"sql is missing."_s);
    const Table found = query(sql, setup.abilities.marketData);
    if (found.rows.isEmpty())
        return {tableText(found, setup.rows)};
    QStringList units;
    for (qsizetype at = 0; at < found.columns.size(); ++at)
        units << unitOf(found, at);
    const QString title = textOf(args[u"title"]);
    QJsonObject view = tableView(title.isEmpty() ? u"Result"_s : title, found, units);
    view[u"sql"] = sql;
    return {tableText(found, setup.rows), view};
}

Result chart(const QJsonObject &args, Setup &setup)
{
    const QString kind = filled(args[u"kind"]) ? textOf(args[u"kind"]) : u"bar"_s, sql = textOf(args[u"sql"]);
    if (kind != u"bar" && kind != u"line" && kind != u"stacked")
        wrong(u"kind must be bar, line or stacked."_s);
    const Table found = query(sql, setup.abilities.marketData);
    const auto every = [&found](qsizetype at, auto test) {
        return std::ranges::all_of(found.rows, [&](const QVariantList &row) { return test(row[at]); });
    };
    const auto isText = [](const QVariant &value) { return value.typeId() == QMetaType::QString; };
    if (found.rows.isEmpty())
        wrong(u"That query found nothing to draw."_s);
    if (found.columns.size() < 2)
        wrong(u"The query needs a label column first and then one or more number columns."_s);
    QStringList labels;
    QList<Series> series;
    if (found.columns.size() == 3 && every(1, isText)) { // label, group, number: turn the groups into series
        QStringList groups;
        QHash<std::pair<QString, QString>, double> table;
        for (const QVariantList &row : found.rows) {
            const QString label = row[0].toString(), group = row[1].toString();
            if (!labels.contains(label))
                labels << label;
            if (!groups.contains(group))
                groups << group;
            table[{label, group}] = row[2].toDouble();
        }
        for (const QString &group : std::as_const(groups)) {
            Series one{group, {}};
            for (const QString &label : std::as_const(labels))
                one.values << table.value({label, group});
            series << one;
        }
    } else {
        for (const QVariantList &row : found.rows)
            labels << row[0].toString();
        for (qsizetype at = 1; at < found.columns.size(); ++at) {
            if (!every(at, [](const QVariant &value) { return isNumber(value) || value.typeId() == QMetaType::Nullptr; }))
                continue;
            Series one{found.columns[at], {}};
            for (const QVariantList &row : found.rows)
                one.values << row[at].toDouble();
            series << one;
        }
    }
    if (series.isEmpty())
        wrong(u"Every column after the first must be a number."_s);
    if (series.size() > 8)
        wrong(u"At most 8 lines or bars per label. Group the rest together."_s);
    if (kind == u"line" && labels.size() == 1)
        wrong(u"There is only one point, %1, so there is no line to draw yet."_s.arg(labels.first()));
    if (labels.size() > 400)
        wrong(u"That is too many points. Group by week or month."_s);
    const QString title = textOf(args[u"title"]);
    QJsonObject view = chartView(kind, title.isEmpty() ? u"Chart"_s : title, labels, series, unitOf(found, found.columns.size() - 1));
    view[u"sql"] = sql;
    return {u"The chart is on screen. Its data:\n"_s + tableText(found, setup.rows), view};
}

Result work(const QJsonObject &args, Setup &)
{
    const QString expression = textOf(args[u"expression"]);
    const QString shown = u"= "_s + QString::number(calculate(expression), 'g', 10);
    return {shown, calcView(expression + u' ' + shown)};
}

// --- The web ---

QJsonObject linksView(const QList<Web::Found> &found, const QString &by)
{
    QJsonArray items;
    for (const Web::Found &one : found)
        items << QJsonObject{{u"title"_s, one.title.isEmpty() ? one.url : one.title}, {u"url"_s, one.url}, {u"date"_s, one.date}};
    return {{u"type"_s, u"links"_s}, {u"items"_s, items}, {u"by"_s, by}};
}

int partSize(const Setup &setup)
{
    return qMax(1000, int(setup.room * 0.9));
}

/// As much of a long text as the model has room for, and where it is in the whole.
std::pair<QString, QString> partOf(const QString &text, const QJsonObject &args, const Setup &setup)
{
    const int size = partSize(setup), count = qMax(1, int((text.size() + size - 1) / size)), part = numberOf(args, u"part"_s, 1, 1, count);
    return {text.mid(qsizetype(part - 1) * size, size), count > 1 ? u", part %1 of %2"_s.arg(part).arg(count) : QString()};
}

Result searchWeb(const QJsonObject &args, Setup &setup)
{
    const auto [found, service] = Web::search(setup.web, textOf(args[u"query"]).trimmed(), setup.stop);
    const int each = qMax(300, setup.room / int(found.size()) - 200);
    QStringList lines{u"Web results, through %1:"_s.arg(service)};
    for (int number = 0; const Web::Found &one : found) {
        lines << u"%1. %2%3"_s.arg(QString::number(++number), one.title, one.date.isEmpty() ? QString() : u" (%1)"_s.arg(one.date));
        lines << one.url << one.text.trimmed().left(each) << QString();
    }
    const QString text = lines.join(u'\n').trimmed();
    setup.seen.unite(Web::links(text));
    return {text, linksView(found, service)};
}

Result readPage(const QJsonObject &args, Setup &setup)
{
    QString url = textOf(args[u"url"]).trimmed();
    while (url.startsWith(u'<') || url.startsWith(u'>'))
        url.remove(0, 1);
    while (url.endsWith(u'<') || url.endsWith(u'>'))
        url.chop(1);
    if (!setup.seen.contains(url))
        wrong(u"Only addresses from a search, from a page you read or from the user can be opened, written exactly as they were given. "
              "Use search_web to find the page."_s);
    const auto [page, by] = Web::read(setup.web, url, setup.stop);
    const auto [text, where] = partOf(page.text, args, setup);
    setup.seen.unite(Web::links(text));
    return {u"%1%2\n%3\n\n"_s.arg(page.title.isEmpty() ? url : page.title, where, url) + text, linksView({{page.title, url}}, by)};
}

// --- The files of a space ---

Result readFile(const QJsonObject &args, Setup &setup)
{
    const QString name = textOf(args[u"file"]);
    const Db db = Db::open();
    const auto text = Files::textOf(db, setup.space, name);
    if (!text) {
        QStringList there;
        for (const QJsonValue &file : Store::files(db, setup.space))
            there << file[u"name"].toString();
        wrong(u"There is no file called %1. There are: %2"_s.arg(name, there.join(u", ")));
    }
    const auto [shown, where] = partOf(*text, args, setup);
    setup.seen.unite(Web::links(shown));
    return {name + where + u"\n\n"_s + shown};
}

Result searchFiles(const QJsonObject &args, Setup &setup)
{
    const QList<Files::Passage> found = Files::search(Db::open(), setup.space, textOf(args[u"words"]));
    if (found.isEmpty())
        wrong(u"None of the files have those words. Try others, or use read_file."_s);
    QStringList pieces;
    qsizetype left = setup.room;
    for (const Files::Passage &passage : found) {
        const QString piece = u"%1, part %2:\n"_s.arg(passage.file).arg(passage.start / partSize(setup) + 1) + passage.text.trimmed();
        left -= piece.size();
        if (!pieces.isEmpty() && left < 0)
            break;
        pieces << piece;
    }
    const QString text = pieces.join(u"\n\n---\n\n");
    setup.seen.unite(Web::links(text));
    return {text};
}

// --- The finance library ---

Result findData(const QJsonObject &args, Setup &setup)
{
    const QList<QJsonObject> offers = Library::find(setup.library, textOf(args[u"need"]), setup.stop);
    if (offers.isEmpty())
        wrong(u"Nothing in the library fits that. Say it another way."_s);
    const int each = qMax(400, setup.room / int(offers.size()) - 50);
    QStringList lines;
    Table table{{u"Source"_s, u"From"_s, u"Price"_s}, {}};
    for (const QJsonObject &offer : offers) {
        const QString provider = offer[u"provider"].toString(), name = provider + u'/' + offer[u"capability"].toString();
        const QString price = Library::price(offer), options = filled(offer[u"options"]) ? compact(offer[u"options"]) : u"[]"_s;
        lines << (u"%1 (%2): "_s.arg(name, price) + textOf(offer[u"description"]).left(300) + u"\noptions: "_s + options).left(each);
        table.rows << QVariantList{filled(offer[u"name"]) ? textOf(offer[u"name"]) : name, provider, price};
    }
    lines << u"Use the cheapest one that answers the question."_s;
    return {lines.join(u"\n\n"), tableView(u"Sources found"_s, table, {u"text"_s, u"text"_s, u"text"_s})};
}

Result getData(const QJsonObject &args, Setup &setup)
{
    static const QRegularExpression ends(u"^/+|/+$"_s);
    const QString source = textOf(args[u"source"]).trimmed().remove(ends), provider = source.section(u'/', 0, 0), capability = source.section(u'/', 1);
    QJsonValue options = args[u"options"];
    if (options.isString())
        options = readJson(options.toString());
    if (capability.isEmpty() || (filled(options) && !options.isObject()))
        wrong(u"Give source as provider/capability, and options as an object."_s);
    const auto [text, cost] = Library::fetch(setup.library, provider, capability, options.toObject(), setup.stop);
    const auto [shown, where] = partOf(text, args, setup);
    setup.seen.unite(Web::links(shown));
    const QString paid = cost > 0 ? u"used %1 Firecrawl credits"_s.arg(cost) : u"used no credits"_s;
    return {u"%1%2 (%3)\n"_s.arg(source, where, paid) + shown, calcView(source + u", "_s + paid)};
}

/// Only settles the questions. They are looked into by the researchers in research.cpp.
Result research(const QJsonObject &args, Setup &)
{
    static const QRegularExpression ends(u"^[ \\-\\n]+|[ \\-\\n]+$"_s);
    const QJsonValue given = args[u"questions"];
    QStringList questions;
    const auto add = [&questions](QString text) {
        if (!text.remove(ends).isEmpty())
            questions << text;
    };
    if (given.isString())
        for (const QString &line : given.toString().split(u'\n'))
            add(line);
    for (const QJsonValue &one : given.toArray()) {
        QStringList words; // some models wrap each one in an object of its own
        for (const QJsonValue &word : one.toObject())
            words << textOf(word);
        add(one.isObject() ? words.join(u' ') : textOf(one));
    }
    if (questions.isEmpty())
        wrong(u"Give questions as a list, each a whole question."_s);
    if (questions.size() > QUESTIONS)
        wrong(u"At most %1 at a time. Join the ones that belong together."_s.arg(QUESTIONS));
    return {.args = {{u"questions"_s, QJsonArray::fromStringList(questions)}}};
}

// --- What the model is told about them ---

const QJsonObject PART = whole(u"Which part of a long result to read, 1 if not said"_s);

const Tools &own()
{
    static const Tools all{
        {u"get_overview"_s, u"Net worth, every account balance, this month's income and spending, budgets and notices."_s, {}, overview,
         says(u"Looking at your accounts"_s)},
        {u"get_spending"_s,
         u"Income and spending by month and category, with a chart. Transfers are left out. For one particular month, such as last month, "
         "give month rather than months."_s,
         {{u"month"_s, text(u"Only this month, as YYYY-MM"_s)},
          {u"months"_s, whole(u"How many months back, this one included"_s)},
          {u"category"_s, text(u"Only this category, for example Dining"_s)}},
         spending,
         says(u"Adding up %1 by month"_s, u"category"_s, u"spending"_s)},
        {u"get_recurring"_s, u"Regular bills and subscriptions, what each costs a month and when it is due next."_s, {}, recurring,
         says(u"Finding bills and subscriptions"_s)},
        {u"get_portfolio"_s, u"Investments: value, holdings, weights, cost, gains and how concentrated they are."_s, {}, MarketTools::portfolio,
         says(u"Looking at your investments"_s)},
        {u"query_data"_s,
         u"Run one SQL SELECT over the money tables, for anything the other tools don't cover."_s,
         {{u"sql"_s, text(u"A SQLite SELECT statement"_s)}, {u"title"_s, text(u"A short name for the result"_s)}},
         look,
         says(u"Looking up %1"_s, u"title"_s, u"your data"_s),
         {u"sql"_s}},
        {u"show_chart"_s,
         u"Draw a chart from a SQL SELECT over the money tables."_s,
         {{u"sql"_s, text(u"First column: label. Then number columns, or a series name and a number"_s)},
          {u"kind"_s, QJsonObject{{u"type"_s, u"string"_s}, {u"enum"_s, QJsonArray{u"bar"_s, u"line"_s, u"stacked"_s}}}},
          {u"title"_s, text(u"The chart's title"_s)}},
         chart,
         says(u"Drawing %1"_s, u"title"_s, u"a chart"_s),
         {u"sql"_s, u"kind"_s, u"title"_s}},
        {u"calculate"_s,
         u"Work out one expression exactly. Has + - * / **, sum, average, min, max, round, pmt(rate, periods, present), "
         "fv(rate, periods, payment, present), pv(rate, periods, payment), nper(rate, payment, present) for how many payments clear a loan, "
         "interest(rate, payment, present) for all its interest, npv(rate, [flows]), irr([flows]), cagr(start, end, years), "
         "pct_change(old, new). Rates are per period: 0.06/12 for 6% a year paid monthly."_s,
         {{u"expression"_s, text(u"For example (4200 - 3650) / 3650"_s)}},
         work,
         [](const QJsonObject &args) { return u"Working out "_s + textOf(args[u"expression"]).left(60); },
         {u"expression"_s}},
    };
    return all;
}

const Tools &web()
{
    static const Tools all{
        {u"search_web"_s,
         u"Search the web, for news, current facts and anything you aren't sure of. Gives titles, addresses and what each page says about it."_s,
         {{u"query"_s, text(u"What to search for. Never put anything about the user in it"_s)}},
         searchWeb,
         says(u"Searching the web for %1"_s, u"query"_s, QString()),
         {u"query"_s}},
        {u"read_page"_s,
         u"Read a web page from a search result, or one the user gave, when the search result doesn't say enough."_s,
         {{u"url"_s, text(u"The address, exactly as it was given"_s)}, {u"part"_s, PART}},
         readPage,
         [](const QJsonObject &args) { return u"Reading "_s + (filled(args[u"url"]) ? Web::site(textOf(args[u"url"])) : u"a page"_s); },
         {u"url"_s}},
    };
    return all;
}

const Tools &files()
{
    static const Tools all{
        {u"search_files"_s,
         u"Find something in the files of the user's space. Gives the pieces that fit best, with the file and the part each is in."_s,
         {{u"words"_s, text(u"Words the piece is likely to have"_s)}},
         searchFiles,
         says(u"Searching the space's files for %1"_s, u"words"_s, u"this"_s),
         {u"words"_s}},
        {u"read_file"_s,
         u"Read a file of the user's space from the start, or one part of a long one."_s,
         {{u"file"_s, text(u"Its name, exactly as listed"_s)}, {u"part"_s, PART}},
         readFile,
         says(u"Reading %1"_s, u"file"_s, u"a file"_s),
         {u"file"_s}},
    };
    return all;
}

const Tools &library()
{
    static const Tools all{
        {u"find_finance_data"_s,
         u"Find a source for company filings, earnings call transcripts, insider trades, interest rates, inflation and other economic figures. "
         "Lists sources with their options and price. Free. Use it before get_finance_data."_s,
         {{u"need"_s, text(u"What you need, for example the risk factors in a company's latest 10-K"_s)}},
         findData,
         says(u"Finding a source for %1"_s, u"need"_s, u"this"_s),
         {u"need"_s}},
        {u"get_finance_data"_s,
         u"Get data from a source that find_finance_data listed. Each use is paid from the user's monthly credits. Another part of the same "
         "result is free."_s,
         {{u"source"_s, text(u"As listed, for example provider/capability"_s)},
          {u"options"_s, QJsonObject{{u"type"_s, u"object"_s}, {u"description"_s, u"What the source needs, as listed"_s}}},
          {u"part"_s, PART}},
         getData,
         [](const QJsonObject &args) {
             return u"Getting data from "_s + (filled(args[u"source"]) ? textOf(args[u"source"]).section(u'/', 0, 0) : u"a source"_s);
         },
         {u"source"_s}},
    };
    return all;
}

const Tool &researching()
{
    static const Tool one{
        u"research"_s,
        u"Have several questions researched at the same time, each by its own researcher who searches, reads and looks things up at length. "
        "Gives back their findings with figures, dates and links."_s,
        {{u"questions"_s,
          QJsonObject{{u"type"_s, u"array"_s},
                      {u"items"_s, QJsonObject{{u"type"_s, u"string"_s}}},
                      {u"description"_s,
                       u"Whole questions. A researcher sees only their own, so each names the company, place, product and period it is about, "
                       "and what to bring back"_s}}}},
        research,
        says(u"Researching"_s),
        {u"questions"_s}};
    return one;
}

} // namespace

QJsonObject Tool::schema() const
{
    return {{u"type"_s, u"function"_s},
            {u"function"_s,
             QJsonObject{{u"name"_s, name},
                         {u"description"_s, description},
                         {u"parameters"_s,
                          QJsonObject{{u"type"_s, u"object"_s},
                                      {u"properties"_s, parameters},
                                      {u"required"_s, QJsonArray::fromStringList(required)}}}}}};
}

Tools Toolbox::available(const Abilities &abilities, bool finance, bool hasFiles)
{
    Tools all;
    if (finance)
        all += own();
    if (PHONE) // which leaves out the portfolio
        all.removeIf([](const Tool &tool) { return tool.name == u"get_portfolio"; });
    if (finance && abilities.codeTool)
        all << MarketTools::program();
    if (finance && abilities.marketData)
        all += MarketTools::all();
    if (finance && abilities.library)
        all += library();
    if (hasFiles)
        all += files();
    if (abilities.web)
        all += web();
    return all;
}

std::pair<Tools, Tools> Toolbox::forResearch(const Tools &tools)
{
    Tools sums{*std::ranges::find(own(), u"calculate"_s, &Tool::name)}, writer{researching()}, theirs;
    writer += sums;
    for (const Tool &tool : tools) {
        if (tool.name == u"run_python" || tool.name == u"value_company")
            writer << tool;
        if (tool.name != u"calculate" && tool.name != u"value_company")
            theirs << tool;
    }
    return {writer, sums + theirs};
}
