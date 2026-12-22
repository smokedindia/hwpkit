# hwpkit

Convert and edit HWP documents with Claude, on macOS and Windows.

```bash
python3 hancom_export.py report.hwp --to hwpx            # headless, no GUI
python3 hancom_export.py report.hwp --to pdf             # Hancom Office for Mac if installed, else rhwp
python3 hancom_export.py report.hwpx --to hwp --force    # same; --force replaces an existing output
python3 hwpx_edit.py highlight report.hwpx out.hwpx --find "some text"
```

On Windows, write `py` instead of `python3`.

| Conversion | Engine | Interrupts you |
|---|---|---|
| `.hwp` → `.hwpx` | hwp2hwpx (Java, macOS), else [rhwp](https://github.com/edwardkim/rhwp) | no |
| → `.pdf`, `.hwp` | Hancom Office HWP for Mac via GUI scripting | yes, a few seconds |
| → `.pdf`, `.hwp` without Hancom for Mac | rhwp | no |
| → `.docx`, `.odt`, … | Hancom Office HWP for Mac only | yes, a few seconds |

| | macOS | Windows |
|---|---|---|
| `.hwp` → `.hwpx`, PDF; `.hwpx` → `.hwp` | yes | yes (rhwp) |
| Edit and compare `.hwpx` | yes | yes |
| `.docx`, `.odt`, … | with Hancom for Mac | no |

`--engine java|rhwp|hancom` forces one engine. Exit codes: 0 ok, 10 encrypted, 11 bad input, 12 unsupported (e.g. HWP 3.x),
16 output exists, 20 environment, 21 cleanup failed, 22 Hancom busy, 23 Hancom unavailable, 24 Java conversion failed,
25 rhwp conversion failed.

## Install as a Claude Code skill

This repo is a Claude Code plugin and its own marketplace. In Claude Code:

```text
/plugin marketplace add smokedindia/hwpkit    # or a local path: /plugin marketplace add ./hwpkit
/plugin install hwpkit@hwpkit-marketplace
```

Then ask Claude things like "convert this .hwp to hwpx" or "export report.hwp to PDF". The skill
(`skills/hwpkit/SKILL.md`) runs a setup check and offers the one-time install below.

To have teammates get it for a project, run once in that project and commit `.claude/settings.json`:

```bash
claude plugin marketplace add <git-url-or-owner/repo> --scope project
```

Each teammate still runs `/plugin install hwpkit@hwpkit-marketplace` once.

## Setup

Requirements: Python 3.9+. Both systems: `python3 engine_rhwp.py --install` (Windows:
`py engine_rhwp.py --install`) downloads a pinned rhwp release and checks its SHA-256. If rhwp does not
start on Windows, install the Microsoft Visual C++ Redistributable.

Optional, macOS only. The Java engine needs Homebrew OpenJDK; the GUI engine needs
Hancom Office HWP for Mac (tested with 12.30, Korean UI).

1. `brew install openjdk`, then `make install` (builds `~/.local/share/hwpkit/hwp2hwpx-all.jar`).
2. For the GUI engine: Hancom Office HWP for Mac, and Accessibility permission for the app that
   runs the script. From Claude Code that is the bundled `claude.app` under
   `~/Library/Application Support/Claude/claude-code/<version>/<hash>/` (see `docs/hwpkit-baseline.md`).
3. Close your own documents in Hancom before a GUI export; the script refuses to run otherwise.

## Tools

- `hwpx_edit.py` adds and removes 형광펜 marks, resizes and moves pictures, adds pictures and rows to
  tables, and sets cell text. It changes only the XML involved and writes a new file. Run it with
  `--help` for all commands.
- `hwpx_compare.py A.hwpx B.hwpx` compares content (paragraphs, tables, images, notes, numbering).

Design and review: `docs/hwp-to-hwpx-converter.md`. Deferred work: `TODOS.md`.

## Credits and license

hwpkit's own code is MIT-licensed (see `LICENSE`). `make install` downloads and builds, on your
machine, [hwp2hwpx](https://github.com/neolord0/hwp2hwpx),
[hwplib](https://github.com/neolord0/hwplib) and [hwpxlib](https://github.com/neolord0/hwpxlib)
by neolord0, licensed under the Apache License 2.0. `engine_rhwp.py --install`
downloads a release of [rhwp](https://github.com/edwardkim/rhwp) by Edward Kim (MIT). This repository
does not include their code or binaries.

Hancom, Hancom Office, HWP and HWPX are trademarks of Hancom Inc. This project is not affiliated
with or endorsed by Hancom. The GUI engine requires a separately licensed copy of Hancom Office
HWP for Mac.
