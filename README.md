<p align="center"><img src="assets/logo.svg" alt="Marmalade" width="120"></p>

<h1 align="center">Marmalade</h1>

<p align="center"><b>Your money, smarter.</b></p>

An AI chat app built for finance, from everyday budgeting to investment research. It runs on your own computer, with a local model or an online one you choose, and keeps your financial data encrypted on your machine.

> **Status: early development.** Chat, finance mode, SimpleFIN and the Money and Portfolio pages work. See [what's built and what isn't](#status).

## What it does

- **Chats with the model you pick.** Marmalade starts [llama.cpp](https://github.com/ggml-org/llama.cpp) for you, works out what fits in your memory, and stops it when you like. You can also point it at an engine you run yourself, such as [Strata](https://github.com/Niko1221/Strata), or at any online service with an OpenAI-style address. It works out how each model likes to be asked, so none of them needs special settings.
- **Shows what a model costs.** Settings, Hardware has live meters for memory, graphics memory and graphics load, with the model engine's share. Graphics readings need an NVIDIA card.
- **Knows your money.** Connect your banks and brokerages through [SimpleFIN](https://beta-bridge.simplefin.org/), which can only read. You get net worth, spending by category, budgets, recurring payments and every transaction. When a lender won't connect or a payment is missing, add it by hand.
- **Follows your investments.** Holdings, gains, how concentrated you are, and your own return against the market. Prices are only fetched again when [Time Regulator](https://github.com/appliedhorology/time-regulator-mcp) says the market has been open. Click a holding for its price history and key figures. You can type in holdings your brokerage doesn't share.
- **Answers from your data.** In Finance mode the model looks things up with tools: your accounts, read-only SQL, charts, an exact calculator and, if you turn it on, market data. You can open every step to see what it ran.
- **Searches the web.** Uses your online model's own search if it has one, then TinyFish, Exa or Tavily with your key, then Exa's free one. A Firecrawl key adds filings, earnings calls and economic data.
- **Researches.** With Research on, it splits a question into parts, looks into them side by side, goes back for what is missing and writes a report with a PDF.
- **Spaces.** Chats about one thing, with shared instructions and files (PDF, Office, CSV, text). Install `poppler-utils` for better PDF tables.
- **Checks its figures.** An answer that quotes amounts without looking anything up is sent back to look them up. Whatever still can't be traced is pointed out.

What Marmalade promises about your data is on one page: [Privacy principles](docs/privacy.md). How the pieces fit is in [Architecture](docs/architecture.md).

## Install

The recommended way will be the ready-made app: an `.exe` for Windows and an `.AppImage` for Linux. They aren't out yet, so for now you build it from source.

### Build from source

You need [git](https://git-scm.com/), [uv](https://docs.astral.sh/uv/), [Node](https://nodejs.org/) and [pnpm](https://pnpm.io/). It has been developed and tested on Debian Linux.

```bash
git clone https://github.com/ncxr1/marmalade.git
cd marmalade
./start
```

Then open <http://127.0.0.1:8000>. Ctrl+C stops it.

On Linux you can have it as a native desktop app instead. `./app install` builds it and adds Marmalade to your app menu and desktop. It stops when you close its window. It needs Qt 6.8, which on Debian is:

```bash
sudo apt install cmake g++ ninja-build qt6-declarative-dev qt6-svg-plugins qml6-module-qtquick-controls qml6-module-qtquick-dialogs
```

## Use it

For an online model, open Settings, Model, and choose Somewhere else. Fill in the address of the service, paste your key and pick a model. Each address keeps its own key and model, so you can switch between them.

To run a model on your own computer you need two things in `~/.local/share/marmalade`: a [llama.cpp release](https://github.com/ggml-org/llama.cpp/releases) unpacked in `engines/llama.cpp/`, and a GGUF model in `models/`. Choose the model at the top of the chat and it loads with your first message. For Finance mode, pick a model that can use tools. Others are told to write their lookups out as text, which is less reliable; the menu says which ones those are.

To look around without connecting a bank, open Money and choose the sample data.

| Command | What it does |
| --- | --- |
| `./start` | Builds the frontend and runs everything as one local process on port 8000. |
| `./app` | Opens the desktop app. |
| `./dev` | Development mode with auto-reload. Open <http://127.0.0.1:5173>. |
| `./check` | Runs every lint, type check and test. |

`./start` and `./dev` listen on `127.0.0.1` only, so nothing else on your network can reach the app.

## Status

| Piece | State |
| --- | --- |
| Streaming chat with saved, searchable conversations | Built |
| Settings that follow the model, memory and engine | Built |
| Engine manager for llama.cpp | Built |
| Strata and other engines, started by you | Built |
| Online models, with your own key | Built |
| Hardware meters (memory and NVIDIA graphics card) | Built |
| Encrypted database, key in the system keyring | Built |
| SimpleFIN | Built |
| Money page: spending, budgets, recurring payments, transactions | Built |
| Portfolio page: holdings, gains, performance | Built |
| Finance mode: tools, tables, charts, figure checks | Built |
| Web search | Built |
| Spaces, with instructions and files | Built |
| Ready-made `.exe` and `.AppImage` | Planned |
| Downloading engines and models from inside the app | Planned |
| File import (OFX, QFX, CSV) | Planned |
| Saving charts to a page | Planned |

## Contributing

Please read [CONTRIBUTING.md](CONTRIBUTING.md). The project is at an early stage, so open an issue before sending a pull request.

## License

[AGPL-3.0-or-later](LICENSE). If you run a modified version of Marmalade as a service for other people, the AGPL requires you to offer them your source code.
