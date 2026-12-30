// SPDX-License-Identifier: AGPL-3.0-or-later
#include "bankfile.h"

#include <QCryptographicHash>
#include <QHash>
#include <QLocale>
#include <QMutex>
#include <QRegularExpression>
#include <QSet>
#include <QStringDecoder>
#include <algorithm>
#include <cmath>
#include <functional>

using namespace Qt::StringLiterals;
using SimpleFin::Transaction;

namespace {

QString hashed(const QString &text)
{
    return QString::fromLatin1(QCryptographicHash::hash(text.toUtf8(), QCryptographicHash::Sha256).toHex().left(32));
}

// --- OFX ---

/// An element. The older kind of OFX doesn't close the ones with a value in them.
struct Node {
    QString name, text;
    QList<Node> inside;

    const Node *find(const QString &wanted) const
    {
        for (const Node &one : inside) {
            if (one.name == wanted)
                return &one;
            if (const Node *deeper = one.find(wanted))
                return deeper;
        }
        return nullptr;
    }
    void all(const QString &wanted, QList<const Node *> &found) const
    {
        for (const Node &one : inside) {
            if (one.name == wanted)
                found << &one;
            else
                one.all(wanted, found);
        }
    }
    QList<const Node *> all(const QString &wanted) const
    {
        QList<const Node *> found;
        all(wanted, found);
        return found;
    }
    QString value(const QString &wanted) const
    {
        const Node *one = find(wanted);
        return one ? one->text : QString();
    }
};

QString unescaped(QString text)
{
    static const QRegularExpression number(u"&#(x?)([0-9a-fA-F]{1,6});"_s);
    for (auto match = number.match(text); match.hasMatch(); match = number.match(text, match.capturedStart() + 1)) {
        const char32_t letter = match.captured(2).toUInt(nullptr, match.captured(1).isEmpty() ? 10 : 16);
        text.replace(match.capturedStart(), match.capturedLength(), QString::fromUcs4(&letter, 1));
    }
    return text.replace(u"&lt;"_s, u"<"_s).replace(u"&gt;"_s, u">"_s).replace(u"&quot;"_s, u"\""_s).replace(u"&apos;"_s, u"'"_s)
        .replace(u"&nbsp;"_s, u" "_s).replace(u"&amp;"_s, u"&"_s).simplified();
}

Node treeOf(const QString &text)
{
    static const QRegularExpression tag(u"<(/?)([A-Za-z0-9_.]+)[^<>]*>([^<]*)"_s);
    const QString body = text.mid(text.indexOf(u"<OFX", 0, Qt::CaseInsensitive));
    QSet<QString> closed;
    for (const auto &match : tag.globalMatch(body))
        if (!match.captured(1).isEmpty())
            closed << match.captured(2).toUpper();
    QList<Node> open{Node{}};
    const auto close = [&open] {
        Node done = open.takeLast();
        open.last().inside << std::move(done);
    };
    for (const auto &match : tag.globalMatch(body)) {
        const QString name = match.captured(2).toUpper(), value = unescaped(match.captured(3));
        if (match.captured(1).isEmpty()) {
            if (value.isEmpty() && closed.contains(name))
                open << Node{name, {}, {}};
            else
                open.last().inside << Node{name, value, {}};
        } else if (std::ranges::any_of(open, [&name](const Node &one) { return one.name == name; })) {
            while (open.last().name != name)
                close();
            close();
        }
    }
    while (open.size() > 1)
        close();
    return open.first();
}

QString ofxDay(const QString &text)
{
    const QDate day = QDate::fromString(text.left(8), u"yyyyMMdd"_s);
    return day.isValid() ? day.toString(Qt::ISODate) : QString();
}

std::optional<double> ofxNumber(QString text)
{
    text = text.contains(u'.') ? text.remove(u',') : text.replace(u',', u'.');
    bool fine = false;
    const double value = text.remove(u' ').toDouble(&fine);
    return fine && std::isfinite(value) ? std::optional(value) : std::nullopt;
}

/// Payments keep the bank's own number for them, so that the same one is known again.
void keep(QList<Transaction> &all, const Transaction &one)
{
    if (one.date.isEmpty())
        return;
    Transaction added = one;
    for (int n = 2;; ++n) {
        const auto same = std::ranges::find(all, added.id, &Transaction::id);
        if (same == all.end())
            break;
        if (same->date == one.date && same->amount == one.amount && same->description == one.description && !one.id.endsWith(u':'))
            return; // twice in the file
        added.id = one.id + u'#' + QString::number(n); // some banks use a number for more than one
    }
    all << added;
}

QList<Transaction> ofxTransactions(const Node &statement)
{
    const QList<const Node *> raw = statement.all(u"STMTTRN"_s);
    // Some banks put "POS PURCHASE" and the like in every name, and who was paid in the memo.
    QSet<QString> names, memos;
    for (const Node *one : raw) {
        names << one->value(u"NAME"_s);
        memos << one->value(u"MEMO"_s);
    }
    const bool memoFirst = names.size() * 2 < memos.size();
    QList<Transaction> found;
    for (const Node *one : raw) {
        const auto amount = ofxNumber(one->value(u"TRNAMT"_s));
        const QString name = one->value(u"NAME"_s), memo = one->value(u"MEMO"_s), check = one->value(u"CHECKNUM"_s);
        QString text = memo.startsWith(name) || (memoFirst && !memo.isEmpty()) ? memo : name; // a long name is cut off, but not in the memo
        if (text.isEmpty())
            text = check.isEmpty() ? one->value(u"TRNTYPE"_s) : u"Check "_s + check;
        if (amount)
            keep(found, {u"ofx:"_s + one->value(u"FITID"_s), ofxDay(one->value(u"DTPOSTED"_s)), *amount, text, false});
    }
    return found;
}

/// What a security is called and its symbol, by its number.
using Securities = QHash<QString, std::pair<QString, QString>>;

void readInvestments(const Node &statement, const Securities &known, SimpleFin::Account &account)
{
    const auto named = [&known](const Node &node) { return known.value(node.value(u"UNIQUEID"_s)); };
    if (const Node *list = statement.find(u"INVTRANLIST"_s))
        for (const Node &one : list->inside) {
            const auto total = ofxNumber(one.value(u"TOTAL"_s));
            if (one.name == u"INVBANKTRAN" || !total)
                continue; // the first are read as payments. Without a total no money moved
            const auto [name, symbol] = named(one);
            const QString what = symbol.isEmpty() ? name : symbol, memo = one.value(u"MEMO"_s);
            const QString did = one.name.startsWith(u"BUY") ? u"Bought"_s : one.name.startsWith(u"SELL") ? u"Sold"_s
                : one.name == u"INCOME" ? one.value(u"INCOMETYPE"_s) == u"INTEREST" ? u"Interest payment"_s : u"Dividend"_s : QString();
            if (one.name == u"REINVEST")
                continue; // paid out and spent again at once
            keep(account.transactions, {u"ofx:"_s + one.value(u"FITID"_s), ofxDay(one.value(u"DTTRADE"_s)), *total,
                                        did.isEmpty() || what.isEmpty() ? (memo.isEmpty() ? did : memo) : did + u' ' + what, false});
        }
    double worth = 0;
    bool cashListed = false;
    const double cash = ofxNumber(statement.value(u"AVAILCASH"_s)).value_or(0);
    for (const Node *one : statement.all(u"INVPOS"_s)) {
        const double shares = ofxNumber(one->value(u"UNITS"_s)).value_or(0);
        const auto value = ofxNumber(one->value(u"MKTVAL"_s));
        if (!shares)
            continue;
        const auto [name, symbol] = named(*one);
        account.holdings << SimpleFin::Holding{symbol, name.isEmpty() ? one->value(u"UNIQUEID"_s) : name, shares, value, std::nullopt};
        worth += value.value_or(0);
        cashListed |= SimpleFin::isCash(symbol, name) && std::abs(value.value_or(0) - cash) < 0.005;
    }
    account.balance = worth + (cashListed ? 0 : cash) + ofxNumber(statement.value(u"MARGINBALANCE"_s)).value_or(0);
}

// --- CSV ---

QRegularExpression words(const char *pattern)
{
    static QHash<const char *, QRegularExpression> all;
    static QMutex guard;
    const QMutexLocker lock(&guard);
    auto found = all.find(pattern);
    if (found == all.end())
        found = all.insert(pattern, QRegularExpression(QString::fromLatin1(pattern), QRegularExpression::CaseInsensitiveOption));
    return *found;
}

QList<QStringList> split(const QString &text, QChar between)
{
    QList<QStringList> rows;
    QStringList row;
    QString cell;
    bool quoted = false;
    const auto endCell = [&] {
        row << cell.simplified();
        cell.clear();
    };
    const auto endRow = [&] {
        endCell();
        if (std::ranges::any_of(row, [](const QString &one) { return !one.isEmpty(); }))
            rows << row;
        row.clear();
    };
    for (qsizetype i = 0; i < text.size(); ++i) {
        const QChar letter = text[i];
        if (quoted) {
            if (letter != u'"')
                cell += letter;
            else if (i + 1 < text.size() && text[i + 1] == u'"')
                cell += text[++i];
            else
                quoted = false;
        } else if (letter == u'"' && cell.trimmed().isEmpty()) {
            quoted = true;
        } else if (letter == between) {
            endCell();
        } else if (letter == u'\n' || letter == u'\r') {
            endRow();
        } else {
            cell += letter;
        }
    }
    endRow();
    return rows;
}

bool isBlank(const QString &text)
{
    return text.isEmpty() || text == u"-" || text == u"--";
}

bool looksLikePayment(const QStringList &row)
{
    int dates = 0, amounts = 0;
    for (const QString &cell : row)
        if (BankFile::dateIn(cell, false) || BankFile::dateIn(cell, true))
            ++dates;
        else if (BankFile::amountIn(cell))
            ++amounts;
    return dates && amounts;
}

/// Whether a column writes its decimals after a comma.
bool commaDecimals(const BankFile::Sheet &sheet, int column)
{
    return std::ranges::any_of(sheet.rows, [column](const QStringList &row) {
        return words(R"(,\d{1,2}\D*$)").match(row.value(column)).hasMatch();
    });
}

QList<std::optional<double>> figures(const BankFile::Sheet &sheet, int column)
{
    const bool comma = column >= 0 && commaDecimals(sheet, column);
    QList<std::optional<double>> found;
    for (const QStringList &row : sheet.rows)
        found << (column < 0 ? std::nullopt : BankFile::amountIn(row.value(column), comma));
    return found;
}

/// How the balance after each payment moves with it: with the amount (1), against it (-1), or neither (0).
/// Also whether the newest payment comes first.
std::pair<int, bool> follows(const QList<std::optional<double>> &amounts, const QList<std::optional<double>> &balances)
{
    int pairs = 0, hits[4] = {};
    for (qsizetype i = 0; i + 1 < amounts.size(); ++i) {
        if (!balances[i] || !balances[i + 1] || !amounts[i] || !amounts[i + 1])
            continue;
        ++pairs;
        const double step = *balances[i + 1] - *balances[i];
        const auto same = [](double a, double b) { return std::abs(a - b) < 0.006; };
        hits[0] += same(step, *amounts[i + 1]);
        hits[1] += same(step, -*amounts[i + 1]);
        hits[2] += same(-step, *amounts[i]);
        hits[3] += same(-step, -*amounts[i]);
    }
    const auto best = std::ranges::max_element(hits) - hits;
    if (pairs < 2 || hits[best] * 3 < pairs * 2)
        return {0, false};
    return {best % 2 ? -1 : 1, best >= 2};
}

/// The word in the marking column that stands for money out.
QString outWord(const BankFile::Sheet &sheet, int column)
{
    QHash<QString, int> times;
    for (const QStringList &row : sheet.rows)
        if (const QString word = row.value(column).toLower(); !word.isEmpty())
            ++times[word];
    QString most;
    for (auto one = times.begin(); one != times.end(); ++one) {
        if (words(R"(^(debit|dr\b|d$|withdraw|out\b|-))").match(one.key()).hasMatch())
            return one.key();
        if (most.isEmpty() || one.value() > times[most] || (one.value() == times[most] && one.key() < most))
            most = one.key();
    }
    return most; // more payments go out than come in
}

} // namespace

namespace BankFile {

std::optional<QString> textOf(const QByteArray &data)
{
    const bool wide = data.startsWith("\xff\xfe") || data.startsWith("\xfe\xff");
    QStringDecoder decoder(wide ? QStringDecoder::Utf16 : QStringDecoder::Utf8);
    QString text = decoder.decode(data);
    if (decoder.hasError()) { // the older Windows letters, which are Latin 1 but for a few signs
        static const QString signs = u"\u20ac\u0081\u201a\u0192\u201e\u2026\u2020\u2021\u02c6\u2030\u0160\u2039\u0152\u008d\u017d\u008f"
                                     "\u0090\u2018\u2019\u201c\u201d\u2022\u2013\u2014\u02dc\u2122\u0161\u203a\u0153\u009d\u017e\u0178"_s;
        text = QString::fromLatin1(data);
        for (QChar &letter : text)
            if (letter >= QChar(0x80) && letter < QChar(0xa0))
                letter = signs[letter.unicode() - 0x80];
    }
    return text.contains(QChar(0)) ? std::nullopt : std::optional(text);
}

bool isOfx(const QString &text)
{
    return text.contains(u"<OFX>", Qt::CaseInsensitive) || text.left(200).contains(u"OFXHEADER", Qt::CaseInsensitive);
}

QList<Found> readOfx(const QString &text)
{
    const Node tree = treeOf(text);
    const QString bank = tree.value(u"ORG"_s);
    Securities securities;
    for (const Node *one : tree.all(u"SECINFO"_s))
        securities[one->value(u"UNIQUEID"_s)] = {one->value(u"SECNAME"_s), one->value(u"TICKER"_s).toUpper()};

    QList<Found> found;
    for (const QString &form : {u"STMTRS"_s, u"CCSTMTRS"_s, u"INVSTMTRS"_s})
        for (const Node *statement : tree.all(form)) {
            const QString number = statement->value(u"ACCTID"_s), type = statement->value(u"ACCTTYPE"_s).toUpper();
            const bool card = form == u"CCSTMTRS", invested = form == u"INVSTMTRS";
            Found one;
            one.source = hashed(form + u'|' + statement->value(invested ? u"BROKERID"_s : u"BANKID"_s) + u'|' + number + u'|' + type);
            one.kind = card ? u"credit"_s : invested ? u"investment"_s : type == u"CREDITLINE" ? u"loan"_s
                : type == u"SAVINGS" || type == u"MONEYMRKT" || type == u"CD" ? u"savings"_s : u"cash"_s;
            one.account.institution = bank;
            one.account.currency = statement->value(u"CURDEF"_s).toUpper();
            const QString name = card ? u"Card"_s : invested ? u"Investments"_s : one.kind == u"savings" ? u"Savings"_s
                : one.kind == u"loan" ? u"Credit line"_s : u"Checking"_s;
            one.account.name = number.size() > 4 ? name + u' ' + number.right(4) : name;
            one.account.transactions = ofxTransactions(*statement);
            if (invested) {
                readInvestments(*statement, securities, one.account);
                one.balanced = statement->find(u"INVPOSLIST"_s) || statement->find(u"INVBAL"_s);
                one.account.balanceDate = ofxDay(statement->value(u"DTASOF"_s));
            } else if (const Node *balance = statement->find(u"LEDGERBAL"_s)) {
                const auto amount = ofxNumber(balance->value(u"BALAMT"_s));
                one.balanced = amount.has_value();
                one.account.balance = amount.value_or(0);
                one.account.balanceDate = ofxDay(balance->value(u"DTASOF"_s));
            }
            one.balanced = one.balanced && !one.account.balanceDate.isEmpty();
            const auto same = std::ranges::find(found, one.source, &Found::source);
            if (same == found.end()) {
                found << one;
                continue;
            }
            // A file can hold a statement for each month.
            QList<Transaction> all = same->account.transactions;
            for (const Transaction &payment : std::as_const(one.account.transactions))
                keep(all, payment);
            if (one.balanced && (!same->balanced || one.account.balanceDate >= same->account.balanceDate))
                *same = one;
            same->account.transactions = all;
        }
    return found;
}

std::optional<QDate> dateIn(const QString &text, bool dayFirst)
{
    if (text.isEmpty() || text.size() > 40)
        return {};
    const auto made = [](int year, int month, int day) -> std::optional<QDate> {
        const QDate date(year < 100 ? 2000 + year : year, month, day);
        return date.isValid() && date.year() >= 1950 && date.year() < 2100 ? std::optional(date) : std::nullopt;
    };
    const auto monthOf = [](const QString &word) {
        for (const QLocale &locale : {QLocale::c(), QLocale()})
            for (int month = 1; month <= 12; ++month)
                if (word.left(3).compare(locale.monthName(month).left(3), Qt::CaseInsensitive) == 0)
                    return month;
        return 0;
    };
    if (const auto m = words(R"(^(\d{4})([-/.]?)(\d{1,2})\2(\d{1,2})(?:[T ,].*)?$)").match(text); m.hasMatch() && (!m.captured(2).isEmpty() || text.size() >= 8))
        return made(m.captured(1).toInt(), m.captured(3).toInt(), m.captured(4).toInt());
    if (const auto m = words(R"(^(\d{1,2})([-/. ])(\d{1,2})\2(\d{4}|\d{2})(?:[ ,].*)?$)").match(text); m.hasMatch()) {
        const int first = m.captured(1).toInt(), second = m.captured(3).toInt();
        return made(m.captured(4).toInt(), dayFirst ? second : first, dayFirst ? first : second);
    }
    if (const auto m = words(R"(^(\d{1,2})[- .]*([^\W\d]{3,})[-., ]*(\d{4}|\d{2})(?:[ ,].*)?$)").match(text); m.hasMatch())
        return made(m.captured(3).toInt(), monthOf(m.captured(2)), m.captured(1).toInt());
    if (const auto m = words(R"(^([^\W\d]{3,})[- .]*(\d{1,2})[-., ]+(\d{4})(?:[ ,].*)?$)").match(text); m.hasMatch())
        return made(m.captured(3).toInt(), monthOf(m.captured(1)), m.captured(2).toInt());
    return {};
}

std::optional<double> amountIn(const QString &text, bool commaDecimals)
{
    static const QRegularExpression form(
        u"^(\\()?\\s*([-+\u2212])?\\s*(?:[A-Z]{0,3}\\p{Sc}|[A-Z]{3})?\\s*([-+\u2212])?\\s*(\\d[\\d.,' \u00a0\u202f]*|[.,]\\d+)"
        "\\s*(?:\\p{Sc}|(?!CR|DR)[A-Z]{3})?\\s*([-\u2212]|CR|DR)?\\s*(\\))?$"_s,
        QRegularExpression::CaseInsensitiveOption);
    const auto match = form.match(text);
    if (!match.hasMatch())
        return {};
    QString digits = match.captured(4);
    static const QRegularExpression gaps(u"[' \u00a0\u202f]"_s);
    digits.remove(gaps);
    digits.remove(commaDecimals ? u'.' : u',');
    if (commaDecimals)
        digits.replace(u',', u'.');
    bool fine = false;
    const double value = digits.toDouble(&fine);
    if (!fine || value > 1e12)
        return {};
    const auto minus = [&match](int n) { return match.captured(n) == u"-" || match.captured(n) == u"\u2212"; };
    const bool below = !match.captured(1).isEmpty() || minus(2) || minus(3) || minus(5) || match.captured(5).compare(u"DR", Qt::CaseInsensitive) == 0;
    return below && value ? -value : value;
}

Sheet readSheet(const QString &text)
{
    // The sign between the cells is the one that gives the most rows with a date and an amount.
    const QString start = text.left(40'000);
    QChar between = u',';
    qsizetype most = 0;
    for (const QChar one : {u',', u';', u'\t', u'|'}) {
        const auto rows = split(start, one);
        if (const qsizetype count = std::ranges::count_if(rows, looksLikePayment); count > most) {
            most = count;
            between = one;
        }
    }
    const QList<QStringList> all = split(text, between);
    const auto first = std::ranges::find_if(all, looksLikePayment);
    Sheet sheet;
    if (first == all.end())
        return sheet;
    sheet.rows = QList<QStringList>(first, all.end());
    if (first != all.begin()) { // what comes before the head is about the file
        const QStringList &above = *(first - 1);
        if (above.size() > 1 && std::ranges::none_of(above, [](const QString &cell) { return amountIn(cell) || dateIn(cell, false); }))
            sheet.head = above;
    }
    qsizetype wide = sheet.head.size();
    for (const QStringList &row : std::as_const(sheet.rows))
        wide = std::max(wide, row.size());
    for (qsizetype c = 0; c < wide; ++c) {
        if (c >= sheet.head.size())
            sheet.head << QString();
        if (sheet.head[c].isEmpty())
            sheet.head[c] = u"Column %1"_s.arg(c + 1);
    }
    return sheet;
}

Columns guess(const Sheet &sheet)
{
    Columns found;
    const int count = int(sheet.head.size());
    enum What { Empty, Date, Figure, Text };
    QList<What> what;
    QList<int> decimals, different;
    for (int c = 0; c < count; ++c) {
        int filled = 0, dates = 0, amounts = 0, points = 0;
        QSet<QString> values;
        for (const QStringList &row : sheet.rows) {
            const QString cell = row.value(c);
            if (isBlank(cell))
                continue;
            ++filled;
            values << cell;
            dates += dateIn(cell, false) || dateIn(cell, true);
            amounts += amountIn(cell).has_value();
            points += words(R"([.,]\d{1,2}\D*$)").match(cell).hasMatch();
        }
        // Some rows at the end can be sums or remarks.
        what << (!filled ? Empty : dates * 10 >= filled * 6 ? Date : amounts * 10 >= filled * 6 ? Figure : Text);
        decimals << points;
        different << int(values.size());
    }
    const auto best = [&](What kind, const std::function<double(int)> &score) {
        int at = -1;
        double most = 0;
        for (int c = 0; c < count; ++c)
            if (what[c] == kind)
                if (const double one = score(c); at < 0 || one > most) {
                    at = c;
                    most = one;
                }
        return at;
    };
    const auto called = [&sheet](int c, const char *pattern) { return words(pattern).match(sheet.head[c]).hasMatch(); };

    found.date = best(Date, [&](int c) { return called(c, "post|book") ? 1.0 : 0.0; });
    found.text = best(Text, [&](int c) {
        const double named = called(c, "descri|narrat|merchant|payee") ? 3 : called(c, R"(\bname\b|detail|memo|particular)") ? 2 : 0;
        return named * 1000 + different[c] / double(sheet.rows.size() + 1);
    });

    // Figures without decimals are more often numbers of checks or accounts.
    QList<int> money;
    for (int c = 0; c < count; ++c)
        if (what[c] == Figure && (decimals[c] || called(c, "amount|debit|credit|withdraw|deposit|balance|paid|money")))
            money << c;
    if (money.isEmpty())
        for (int c = 0; c < count; ++c)
            if (what[c] == Figure)
                money << c;
    QHash<int, QList<std::optional<double>>> values;
    for (const int c : std::as_const(money))
        values[c] = figures(sheet, c);
    for (const int c : std::as_const(money))
        if (found.balance < 0 && called(c, "balance"))
            found.balance = c;

    // Two columns of which each row fills one are money out and money in.
    for (const int a : std::as_const(money))
        for (const int b : std::as_const(money)) {
            if (a >= b || a == found.balance || b == found.balance || found.out >= 0)
                continue;
            int one = 0, both = 0, left = 0;
            for (qsizetype r = 0; r < sheet.rows.size(); ++r) {
                const bool first = values[a][r].value_or(0) != 0, second = values[b][r].value_or(0) != 0;
                one += first != second;
                both += first && second;
                left += first && !second;
            }
            if (both * 10 > one || (!called(a, "debit|credit|out|in|withdraw|deposit") && (!left || left == one)))
                continue;
            const char *out = R"(debit|withdraw|\bout\b|charge|payment)", *in = R"(credit|deposit|\bin\b|receiv)";
            const bool swapped = called(b, out) || called(a, in) || (!called(a, out) && !called(b, in) && left * 2 < one);
            found.out = swapped ? b : a;
            found.in = swapped ? a : b;
        }
    if (found.out < 0) {
        double most = -1;
        for (const int c : std::as_const(money)) {
            if (c == found.balance)
                continue;
            const double score = (called(c, "amount|value|total") ? 1 : 0) + decimals[c] / double(sheet.rows.size() + 1);
            if (score > most) {
                most = score;
                found.amount = c;
            }
        }
    }
    if (found.amount >= 0) {
        const auto &amounts = values[found.amount];
        for (const int c : std::as_const(money))
            if (found.balance < 0 && c != found.amount && follows(amounts, values[c]).first)
                found.balance = c;
        const auto above = std::ranges::count_if(amounts, [](const auto &one) { return one && *one > 0; });
        const auto below = std::ranges::count_if(amounts, [](const auto &one) { return one && *one < 0; });
        if (!below)
            for (int c = 0; c < count && found.mark < 0; ++c) {
                const bool few = what[c] == Text && c != found.text && different[c] <= 4;
                const bool ways = std::ranges::any_of(sheet.rows, [c](const QStringList &row) {
                    return words(R"(^(debit|credit|dr|cr|d|c|withdrawal|deposit|in|out)\b)").match(row.value(c)).hasMatch();
                });
                if (few && ways)
                    found.mark = c;
            }
        const int moves = found.balance >= 0 ? follows(amounts, values[found.balance]).first : 0;
        // More payments go out than come in, so the sign most of them have is the one for money out.
        found.flipped = found.mark < 0 && (moves ? moves < 0 : above > below);
    }

    if (found.date >= 0) {
        bool firstDay = false, firstMonth = false, either = false;
        for (const QStringList &row : sheet.rows) {
            const auto day = dateIn(row.value(found.date), true), month = dateIn(row.value(found.date), false);
            firstDay |= day && !month;
            firstMonth |= month && !day;
            either |= day && month && *day != *month;
        }
        const QString here = QLocale().dateFormat(QLocale::ShortFormat);
        found.unsure = either && firstDay == firstMonth;
        found.dayFirst = found.unsure ? here.indexOf(u'd') < here.indexOf(u'M') : firstDay;
    }
    return found;
}

std::pair<Found, int> readRows(const Sheet &sheet, const Columns &columns)
{
    Found found;
    found.source = hashed(u"csv|"_s + sheet.head.join(u'|'));
    if (!columns.complete())
        return {found, 0};
    const auto amounts = figures(sheet, columns.amount), outs = figures(sheet, columns.out), ins = figures(sheet, columns.in),
               balances = figures(sheet, columns.balance);
    const QString out = columns.mark >= 0 ? outWord(sheet, columns.mark) : QString();
    int left = 0;
    qsizetype first = -1, last = -1;
    for (qsizetype r = 0; r < sheet.rows.size(); ++r) {
        const auto day = dateIn(sheet.rows[r].value(columns.date), columns.dayFirst);
        std::optional<double> amount;
        if (columns.amount < 0) {
            if (outs[r] || ins[r])
                amount = std::abs(ins[r].value_or(0)) - std::abs(outs[r].value_or(0));
        } else if (amounts[r]) {
            amount = columns.mark >= 0 ? sheet.rows[r].value(columns.mark).toLower() == out ? -std::abs(*amounts[r]) : std::abs(*amounts[r])
                : columns.flipped      ? -*amounts[r]
                                       : *amounts[r];
        }
        if (!day || !amount) {
            ++left;
            continue;
        }
        const QString text = columns.text < 0 ? QString() : sheet.rows[r].value(columns.text);
        found.account.transactions << Transaction{u"csv:"_s, day->toString(Qt::ISODate), *amount, text.isEmpty() ? u"No description"_s : text, false};
        if (balances[r]) {
            first = first < 0 ? r : first;
            last = r;
        }
    }
    if (first >= 0) {
        // The balance is the one next to the newest payment, which is at the top or at the bottom.
        QList<std::optional<double>> moved;
        for (qsizetype r = 0; r < sheet.rows.size(); ++r)
            moved << (columns.amount >= 0 ? amounts[r] : outs[r] || ins[r] ? std::optional(std::abs(ins[r].value_or(0)) - std::abs(outs[r].value_or(0))) : std::nullopt);
        const auto [way, newestFirst] = follows(moved, balances);
        const auto top = *dateIn(sheet.rows[first].value(columns.date), columns.dayFirst), end = *dateIn(sheet.rows[last].value(columns.date), columns.dayFirst);
        const bool atTop = top != end ? top > end : way ? newestFirst : true;
        found.balanced = true;
        found.account.balance = *balances[atTop ? first : last];
        found.account.balanceDate = (atTop ? top : end).toString(Qt::ISODate);
    }
    return {found, left};
}

QJsonObject Columns::json() const
{
    return {{u"date"_s, date}, {u"text"_s, text}, {u"amount"_s, amount}, {u"out"_s, out}, {u"in"_s, in}, {u"mark"_s, mark}, {u"balance"_s, balance},
            {u"flipped"_s, flipped}, {u"day_first"_s, dayFirst}, {u"unsure"_s, unsure}};
}

Columns Columns::from(const QJsonObject &given, int count)
{
    const auto column = [&](const QString &name) {
        const int at = given[name].toInt(-1);
        return at >= 0 && at < count ? at : -1;
    };
    return {column(u"date"_s), column(u"text"_s), column(u"amount"_s), column(u"out"_s), column(u"in"_s), column(u"mark"_s), column(u"balance"_s),
            given[u"flipped"].toBool(), given[u"day_first"].toBool(), given[u"unsure"].toBool()};
}

} // namespace BankFile
