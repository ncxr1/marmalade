<p align="center"><img src="assets/logo.svg" alt="Marmalade" width="120"></p>

<h1 align="center">Marmalade</h1>

<p align="center"><b>Your money, smarter.</b></p>

<p align="center"><img src="assets/screenshot.png" alt="The Money page, with sample data" width="800"></p>

An AI chat app for your finances. It runs on your computer and keeps your data encrypted.

> **v1.0.0-alpha.** Expect rough edges.

## Features

- **Any model:** local or online
- **Money:** spending, budgets and bills
- **Portfolio:** holdings and gains
- **Bank sync:** [SimpleFIN](https://beta-bridge.simplefin.org/), or OFX, QFX and CSV files
- **Finance mode:** answers from your own accounts
- **Research:** reports with PDF export
- **Web search**
- **Spaces:** keep related chats and files together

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
