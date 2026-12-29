# Privacy principles

Marmalade handles bank balances, transactions and investments. These are the rules it is built around.

## The principles

1. **Local first.** The app and your data are on your computer, and so is the model unless you choose an online one. No account, no sign-up, no server of ours.
2. **Your financial data is encrypted on disk.** The database is encrypted with SQLCipher (AES-256). The key is kept in your operating system's keyring, so the app opens without a password. Where it makes sense, other stored data is encrypted too.
3. **No telemetry.** Marmalade doesn't send usage data, crash reports or analytics anywhere.
4. **Nothing leaves your machine unless you turn it on.** The app only makes network requests that you set up or trigger yourself. These are listed below.
5. **The model only sees what a question needs.** It reaches your data through tools, starting with read-only SQL, and every answer shows the query it ran. It can't change your data, and accounts you hide are hidden from it too.
6. **No secret network surface.** Marmalade is one program and listens on nothing. A local model's engine listens on `127.0.0.1` only.

## The network requests Marmalade can make

All of these are off until you use them.

- Syncing accounts from SimpleFIN, once you paste in your own token. After that it syncs once a day while Marmalade is open, and you can turn that off. Those requests go to SimpleFIN, so they are covered by its privacy policy, not ours.
- Fetching prices, price history and company figures from Yahoo Finance, if you turn on live market data. It is sent ticker symbols and nothing else: no amounts, no number of shares.
- With live market data on, asking TradingView or CoinGecko when Yahoo has no answer (ticker symbols only), and Forex Factory for the week's events.
- With live market data on, asking [Time Regulator](https://github.com/appliedhorology/time-regulator-mcp) whether a market has been open. It is sent an exchange's code and when prices were last fetched, and nothing about what you hold.
- Web search, if you turn on Web. The search words and page addresses go to the search service. When a result is a Google link, Google is asked where it leads.
- Lookups in Firecrawl's finance library, if you add a key.
- Sending your messages, and what is looked up to answer them, to an online model, if you connect one. They are covered by that service's privacy policy, not ours.

## What this does and doesn't protect against

Encrypting the database with a key in your keyring protects your data if someone copies the database file, a backup or the disk. It doesn't protect against malware that runs as your own user, because anything running as you can ask the keyring for the key while you're logged in. A stricter option, with a passphrase and auto-lock, may come later.

## Where things are

The database is `~/.local/share/marmalade/marmalade.db`. It holds your chats, accounts and transactions, and the text of the files you add to spaces, and it is encrypted. A database from an older version is encrypted the first time a newer Marmalade opens it.

The database key, your SimpleFIN access key and the keys for an online model, web search and Firecrawl are in the system keyring. A key is only sent to the address it was saved for. If the database key is lost, the database can't be opened, by you or by us. Settings such as the theme and the chosen model, along with any instructions you write for the assistant, are in a plain file next to it, readable only by your user.

## Found a problem?

If you find a way Marmalade breaks one of these principles, please open an issue.
