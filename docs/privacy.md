# Privacy principles

Marmalade handles bank balances, transactions and investments. These are the rules it is built around.

## The principles

1. **Local first.** The app, the model and your data all run on your computer. No account, no sign-up, no server of ours.
2. **Your financial data is encrypted on disk.** The database is encrypted with SQLCipher (AES-256). The key is kept in your operating system's keyring, so the app opens without a password. Where it makes sense, other stored data is encrypted too.
3. **No telemetry.** Marmalade doesn't send usage data, crash reports or analytics anywhere.
4. **Nothing leaves your machine unless you turn it on.** The app only makes network requests that you set up or trigger yourself. These are listed below.
5. **The model only sees what a question needs.** It reaches your data through tools, starting with read-only SQL, and every answer shows the query it ran. It can't change your data.
6. **No secret network surface.** The backend listens on `127.0.0.1` only.

## The network requests Marmalade can make

All of these are off until you use them.

- Downloading an engine or a model, which Marmalade asks about first.
- Syncing accounts from SimpleFIN, once you paste in your own token. That request goes to SimpleFIN, so it is covered by their privacy policy, not ours.
- Fetching prices and company data from providers you choose, such as yfinance, if you ask for market data.

Importing OFX, QFX and CSV files is entirely local.

## What this does and doesn't protect against

Encrypting the database with a key in your keyring protects your data if someone copies the database file, a backup or the disk. It doesn't protect against malware that runs as your own user, because anything running as you can ask the keyring for the key while you're logged in. A stricter option, with a passphrase and auto-lock, may come later.

## Status

These are the rules the project is being built to. Today the app saves your conversations in a local SQLite file (`~/.local/share/marmalade/marmalade.db`, readable only by your user) that is **not yet encrypted**. Encryption lands with the encrypted database card, so until then don't put real account numbers or balances in chats. The app makes no network calls of its own. This page is updated as features land.

## Found a problem?

If you find a way Marmalade breaks one of these principles, please open an issue.
