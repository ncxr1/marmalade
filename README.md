<p align="center"><img src="assets/logo.svg" alt="Marmalade" width="120"></p>

# Marmalade

An AI chat app with a finance harness, for personal finance and investment research. It runs on your own computer, with a local model, and your financial data stays on your machine.

> **Status: early development.** You can chat with a local model and your conversations are saved. The engine manager, the encrypted database and the finance tools are planned and not built yet. See [what's built and what isn't](#status).

## What it will do

- **Chat with a local model.** [llama.cpp](https://github.com/ggml-org/llama.cpp) is the default engine, and [Strata](https://github.com/Niko1221/Strata) is supported as an alternative. Only one runs at a time.
- **Know your money.** Import accounts and transactions from OFX, QFX and CSV files, and later pull them from SimpleFIN. Everything is stored in an encrypted database on your machine.
- **Answer from your data, not from guesses.** The model gets tools, starting with read-only SQL over your own data, and shows the query it ran.
- **Show its work.** Answers can come back as real tables and charts.
- **Research markets and companies** with price and filing data, with sources shown.

What Marmalade promises about your data is on one page: [Privacy principles](docs/privacy.md). How the pieces fit is in [Architecture](docs/architecture.md).

## Run it

You need [uv](https://docs.astral.sh/uv/), [Node](https://nodejs.org/) and [pnpm](https://pnpm.io/). It has been developed on Debian Linux.

```bash
git clone https://github.com/ncxr1/marmalade.git
cd marmalade
./start
```

Then open <http://127.0.0.1:8000>. Until the engine manager exists, start the model yourself in another terminal with `./engine` (see the script for what it expects). Ctrl+C stops either one.

| Command | What it does |
| --- | --- |
| `./start` | Builds the frontend and runs everything as one local process on port 8000. |
| `./dev` | Development mode with auto-reload. Open <http://127.0.0.1:5173>. |
| `./check` | Runs every lint, type check and test. |

`./start` and `./dev` listen on `127.0.0.1` only, so nothing else on your network can reach the app.

## Status

| Piece | State |
| --- | --- |
| Backend (FastAPI) and frontend (React) skeleton | Built |
| Streaming chat and saved conversations | Built (saved in a plain, not yet encrypted, local file) |
| Local checks (`./check`) and commit hook | Built |
| Engine manager (llama.cpp, Strata) | Planned |
| Encrypted database | Planned |
| File import (OFX, QFX, CSV) | Planned |
| Finance tools, tables and charts | Planned |

## Contributing

Please read [CONTRIBUTING.md](CONTRIBUTING.md). The project is at an early stage, so open an issue before sending a pull request.

## License

[AGPL-3.0-or-later](LICENSE). If you run a modified version of Marmalade as a service for other people, the AGPL requires you to offer them your source code.
