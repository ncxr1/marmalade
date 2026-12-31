<p align="center"><img src="assets/logo.svg" alt="Marmalade" width="120"></p>

<h1 align="center">Marmalade</h1>

<p align="center"><b>Your money, smarter.</b></p>

<p align="center"><img src="assets/screenshot.png" alt="The Money page, with sample data" width="800"></p>

An AI chat app built for finance, from everyday budgeting to investment research. It runs on your computer, works with local or online models, and keeps your financial data encrypted.

> **v1.0.0-alpha.** Expect rough edges.

## Features

- **Finance mode:** ask about your own money. The model looks it up with read-only SQL, charts and a calculator, and shows every step.
- **Figure checks:** amounts it can't trace to a source are flagged.
- **Money:** net worth, spending by category, budgets, recurring payments and transactions.
- **Portfolio:** holdings, gains, concentration and your return against the market.
- **Bank data:** sync through [SimpleFIN](https://beta-bridge.simplefin.org/), or import OFX, QFX and CSV files.
- **Research:** splits a question into parts, searches the web and writes a report with a PDF.
- **Spaces:** chats that share instructions and files.
- **Any model:** [llama.cpp](https://github.com/ggml-org/llama.cpp) on your computer, or any OpenAI-compatible service.

## Install

No ready-made app yet. To build it you need [git](https://git-scm.com/), [uv](https://docs.astral.sh/uv/), [Rust](https://rustup.rs/) and Qt 6.8. On Debian:

```bash
sudo apt install cmake g++ ninja-build libssl-dev qt6-declarative-dev qt6-svg-plugins qml6-module-qtquick-controls qml6-module-qtquick-dialogs
git clone https://github.com/ncxr1/marmalade.git
cd marmalade
./app install
```

## Use

- **Online model:** Settings, Model, Somewhere else. Add the address and your key.
- **Local model:** in `~/.local/share/marmalade`, unpack [llama.cpp](https://github.com/ggml-org/llama.cpp/releases) into `engines/llama.cpp/` and put a GGUF model in `models/`.
- **Just looking:** open Money and choose the sample data.

## Planned

- Ready-made `.exe`, `.AppImage` and APK
- Downloading models inside the app
- Saving charts to a page

[Privacy principles](docs/privacy.md) · [Contributing](CONTRIBUTING.md) · [AGPL-3.0-or-later](LICENSE)
