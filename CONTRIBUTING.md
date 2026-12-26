# Contributing

Marmalade is at an early stage. Please open an issue to talk about a change before you send a pull request.

## Set up

You need [uv](https://docs.astral.sh/uv/), Node and pnpm.

```bash
git clone https://github.com/ncxr1/marmalade.git
cd marmalade
./check --install-hooks
./start
```

`./dev` runs the app with auto-reload. See the [README](README.md) for ports.

## Run the checks

```bash
./check
```

This runs ruff (lint and format), pyright and pytest for the backend, eslint, tsc and Vitest for the frontend, and builds and tests the desktop app. It prints each step and lists any that failed.

`./check --quick` skips pyright and the tests. The commit hook installed by `./check --install-hooks` runs the quick version and refuses the commit if something fails.

There is no CI yet. Please run `./check` before you push.

## Conventions

- Add `# SPDX-License-Identifier: AGPL-3.0-or-later` (or `//` in TypeScript, C++ and QML) at the top of each source file.
- Python: ruff formats it, and `marmalade/` is type-checked strictly with pyright.
- Add a test for logic you add.
- Commit messages are one short line, with no description.

## Privacy

Changes must respect the [privacy principles](docs/privacy.md). In particular, don't add telemetry, and don't add network calls that run without the user asking for them.

## License

Marmalade is AGPL-3.0-or-later. See [LICENSE](LICENSE).
