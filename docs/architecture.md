# Architecture

Marmalade is one local app. Nothing in it needs the internet to work, apart from things you turn on, like syncing your bank.

```mermaid
flowchart LR
    UI["Window<br/>QML"] --> API["Backend<br/>C++"]
    API -->|"OpenAI-compatible API"| ENG["Engine<br/>llama.cpp, Strata or online"]
    API --> DB[("Encrypted database<br/>SQLite + SQLCipher")]
    API --> PY["Helper<br/>Python, when needed"]
    PY -.->|"if turned on"| YF["Yahoo Finance"]
    PY --> BOX["Sealed box for<br/>the model's programs"]
    API -.->|"if connected"| SF["SimpleFIN"]
    API -.->|"if turned on"| WEB["Web search"]
    API -.->|"if turned on"| TR["Time Regulator"]
```

Unless you choose an online model, everything runs on your machine. Nothing listens on the network.

## The pieces

**Window.** A native Qt 6 app in C++ and QML that draws all of its own controls, tables, charts and PDF reports.

**Backend.** Part of the same program (`native/engine/`). It owns everything that matters: it starts and stops the engine, runs the tool loop, reads and writes the database, and streams replies to the window. The window asks it for things by a method and a path, each on a thread of its own.

**Helper.** Yahoo Finance's figures and the box for the model's programs have no good C++ version, so a small Python program does those (`backend/marmalade/helper.py`). It starts when something needs it and ends after five minutes without work.

**The Python backend.** The backend was first written in Python, and `backend/marmalade/` still has it, to check the C++ one against. The same tests run on both, and `test_native.py` compares them answer by answer. The app only uses the helper from it.

**On Android.** The same app without the helper, so it has no portfolio, market data or local models. `android/build.py` builds it.

**Engine.** The program that runs the model. Marmalade starts and stops llama.cpp (`llama-server`) itself. It reads the model file and the free memory to decide how much goes on the graphics card and how long a conversation can be. Strata, or anything else with an OpenAI-compatible API, works too when you start it yourself and give its address. So does an online service, with a key and a choice of its models. Only one engine runs at a time, because a 6 GB graphics card can't hold two.

**Any model.** Models and services differ in which options they accept, how they show their thoughts and how they ask for a tool. `wire.cpp` is the one place that deals with this, and it holds no list of model names. It asks in the fullest way first. If a service turns that down, it reads why, asks again without the part that was refused, and remembers it while Marmalade is open. A model that can't call tools gets them described as text and writes its calls out. A model that turns out to follow a shorter conversation than it said gets the oldest messages left out.

**Database.** SQLite, encrypted with SQLCipher. It holds accounts, transactions, holdings and chat history. The encryption key lives in your operating system's keyring, so the app opens without a password.

## How a question is answered

1. You type a question.
2. If the model isn't loaded yet, or its settings changed, the backend starts it.
3. In Finance mode the backend sends the question with the available tools. In a plain chat there are no tools.
4. If the model asks for a tool, such as a read-only SQL query, the backend runs it against the database and sends the result back. This repeats until the model has an answer or reaches the limit in Settings.
5. The answer streams back as it is written. Tables and charts arrive as structured data that the window draws, not as pictures.
6. Every amount and percentage in the finished answer is compared with what the tools returned, and simple sums of those are worked out again. Those that can't be traced are listed under it. It is a safety net, not a guarantee: small rounded amounts can match by luck.

## Choices worth knowing

- **One program.** It starts faster, uses less memory and has nothing to expose.
- **Read-only SQL for the model.** The model can look things up in your data but can't change it. It only sees a few views, without hidden accounts, and SQLite itself refuses anything but reading.
- **Research in parts.** Each question of a report is looked into in a conversation of its own, so what it reads doesn't crowd out the rest. Only the findings reach the one that writes, and its figures are checked against them.
- **One source for every number.** The pages and the tools call the same code, so an answer can't disagree with the screen.
- **Settings know about each other.** One plan is worked out from the settings, the model and the memory. The engine, the chat and the notes in Settings all follow it.
- **Generated code runs sealed off.** The Python tool runs in a Python built for WebAssembly, with no files, no network and tight limits. The build fetches it.
- **The app never opens web pages itself.** The search service does, and only addresses you wrote or a search returned.
- **Local checks, no CI for now.** `./check` runs every lint, type check and test on your machine.

## Where things live

| Path | What's there |
| --- | --- |
| `native/` | The window and its tests |
| `native/engine/` | The backend |
| `native/reader/` | Reads documents, in Rust |
| `backend/marmalade/` | The Python helper, and the first backend |
| `backend/tests/` | Tests for both backends |
| `android/` | The Android build |
| `assets/` | The logo and the font |
| `docs/` | This page and the privacy principles |
