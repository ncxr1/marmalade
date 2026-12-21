# Architecture

Marmalade is one local app made of four parts. Nothing in it needs the internet to work, apart from things you ask for, like downloading a model.

```mermaid
flowchart LR
    UI["Frontend<br/>React in your browser"] -->|"HTTP + streaming (SSE)"| API["Backend<br/>Python, FastAPI"]
    API -->|"OpenAI-compatible API"| ENG["Engine<br/>llama.cpp or Strata"]
    API --> DB[("Encrypted database<br/>SQLite + SQLCipher")]
    API --> TOOLS["Finance tools<br/>read-only SQL, market data"]
    TOOLS --> DB
```

Everything runs on your machine, and the backend listens on `127.0.0.1` only.

## The pieces

**Frontend.** A React and TypeScript app built with Vite. It shows the chat, tables and charts. It only talks to the backend.

**Backend.** A Python FastAPI app, managed with uv. It owns everything that matters: it starts and stops the engine, runs the tool loop, reads and writes the database, and streams replies to the frontend. In the built app it also serves the frontend files, so Marmalade is a single local process.

**Engine.** The program that runs the model. llama.cpp (`llama-server`) is the default and Strata is the alternative. Both are driven through an OpenAI-compatible API, so the chat code is the same for either. Only one engine runs at a time, because a 6 GB graphics card can't hold two.

**Database.** SQLite, encrypted with SQLCipher. It holds accounts, transactions, holdings and chat history. The encryption key lives in your operating system's keyring, so the app opens without a password. DuckDB may be added later for market data and heavy analysis.

## How a question is answered

1. You type a question in the browser.
2. The backend sends it, with the available tools, to the engine.
3. If the model asks for a tool, such as a read-only SQL query, the backend runs it against the database and sends the result back. This repeats until the model has an answer.
4. The answer streams back to your browser as it is written. Tables and charts arrive as structured data that the frontend draws, not as pictures.

## Choices worth knowing

- **One process, one port.** Fewer moving parts, and nothing to expose.
- **Streaming with SSE.** Replies only flow one way, from server to browser, so server-sent events are enough. WebSockets would add complexity for no gain.
- **Read-only SQL for the model.** The model can look things up in your data but can't change it.
- **Local checks, no CI for now.** `./check` runs every lint, type check and test on your machine.

## Where things live

| Path | What's there |
| --- | --- |
| `backend/marmalade/` | The FastAPI app |
| `backend/tests/` | Python tests |
| `frontend/src/` | The React app and its tests |
| `assets/` | The logo, also served as the frontend's public files |
| `docs/` | This page and the privacy principles |
