---
name: hwpkit
description: Convert and edit Hangul (HWP/HWPX) documents on macOS and Windows. Use when the user wants to turn a .hwp file into .hwpx (editable OWPML XML), export .hwp/.hwpx to PDF, .docx, .odt or back to .hwp, highlight text (형광펜), resize, move or insert pictures, add table rows or fill cells, or compare two .hwpx files for lost content. Also use whenever a task needs to read, review or edit the contents of a .hwp or .hwpx file, even if conversion is not mentioned — convert .hwp to .hwpx first (headless, the original is kept) and work on that. Triggers include "hwp", "hwpx", "한글 파일", "한글 문서 변환", "형광펜", "PDF로 저장", "hwp to pdf".
---

# hwpkit

| Conversion | Engine (`auto`) | Effect on the user's screen |
|---|---|---|
| `.hwp` → `.hwpx` | headless Java (macOS), else rhwp; Hancom for Mac only if those fail | none, unless Hancom is reached |
| → `.pdf`, `.hwp` | Hancom Office HWP for Mac if installed, else headless rhwp | Hancom: comes to the front for about 4-7 s; rhwp: none |
| → `.docx`, `.odt`, `.html`, `.rtf`, `.txt` | Hancom Office HWP for Mac only | same |

On Windows only rhwp is available: `.hwp` → `.hwpx`, PDF, and `.hwpx` → `.hwp`. Editing and comparing
`.hwpx` work the same on both systems.

Scripts live in the plugin root, `${CLAUDE_PLUGIN_ROOT}`. Always quote paths: Korean
file names often contain spaces and parentheses. The commands below say `python3`; **on Windows use
`py`** (`python3` there is often a Microsoft Store placeholder that does nothing).

## Setup check (once per session, before the first conversion)

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/engine_rhwp.py" --check
python3 "${CLAUDE_PLUGIN_ROOT}/engine_java.py" --check    # macOS only
```

- One of them exits 0: ready for `.hwp` → `.hwpx`. PDF without Hancom for Mac needs rhwp.
- Neither does: tell the user it needs a one-time download from github.com/edwardkim/rhwp (checksum
  verified, into `~/.local/share/hwpkit`), then with their OK run
  `python3 "${CLAUDE_PLUGIN_ROOT}/engine_rhwp.py" --install`.
- On Windows, if rhwp will not start, the user needs the Microsoft Visual C++ Redistributable.
- The Java engine is an optional extra on macOS: `brew install openjdk`, then
  `make -C "${CLAUDE_PLUGIN_ROOT}" install`.

GUI exports additionally need Hancom Office HWP for Mac and the macOS Accessibility permission
for the app running Claude. Do not try to change that permission yourself; if a GUI export
exits 23 with "Accessibility not granted", give the user the message's System Settings path.

## Convert

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/hancom_export.py" "<input>" --to <hwpx|pdf|hwp|docx|odt|html|rtf|txt> [-o "<output>"] [--force]
```

- Output defaults to the input path with the new extension. The script never overwrites:
  pass `--force` only when the user asked to replace an existing file.
- `--engine java|rhwp|hancom` forces an engine; the default `auto` is right almost always.
- A PDF from rhwp is an approximation of Hancom's layout, and leaves out 형광펜 highlights. When the PDF is
  the final deliverable, say so and suggest saving it from Hancom itself.
- Before a GUI export, tell the user Hancom will take over the screen briefly, and that their
  own Hancom documents must be saved and closed (the script refuses otherwise, exit 23).
- Converting several files to PDF: run them back to back in one go so the interruption is a
  single burst, not spread out.

## Exit codes and what to tell the user

| Code | Meaning | Action |
|---|---|---|
| 0 | done; stdout is the output path | report the path |
| 10 | encrypted / password-protected | cannot convert; ask the user to remove the password in Hancom |
| 11 | corrupt or not an HWP file | report; do not retry |
| 12 | unsupported (e.g. HWP 3.0) | suggest opening and re-saving it in Hancom once |
| 16 | output exists | ask before re-running with `--force` |
| 20 | environment (no engine for this conversion) | run the setup check |
| 21 | a Hancom window could not be closed | tell the user which window is left open |
| 22 | Hancom busy with another hwpkit run | wait and retry once |
| 23 | Hancom unavailable (user documents open, permission missing, GUI timeout) | relay the message; nothing was written |
| 24 | Java conversion failed | if `--engine java` was forced, retry with `auto`; else no other engine is installed |
| 25 | rhwp conversion failed | relay the message; the file may be damaged or unsupported |

## Checking a conversion

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/hwpx_compare.py" "<a.hwpx>" "<b.hwpx>"
```

Compares body text, tables (size, merged cells, cell text), images, foot/endnotes, memos,
headers/footers and numbering. Exit 0 equivalent, 3 differences listed, 11 unreadable. Use it
when the user asks whether a conversion lost anything (for example, Java output vs a .hwpx
saved by Hancom).

## Editing a document

Convert `.hwp` to `.hwpx` first. Use `hwpx_edit.py` for what it covers; it changes only the XML
involved, copies everything else byte for byte, and always writes a new file.

```bash
E="${CLAUDE_PLUGIN_ROOT}/hwpx_edit.py"
python3 "$E" pics in.hwpx                                   # list pictures: number, size, position
python3 "$E" set-pic in.hwpx out.hwpx --pic 0 --width 60    # mm; keeps the proportions
python3 "$E" set-pic in.hwpx out.hwpx --pic 0 --inline no --x 25 --y 10
python3 "$E" highlight in.hwpx out.hwpx --find "text" [--color FFFF99] [--nth N]
python3 "$E" unhighlight in.hwpx out.hwpx [--color FFFF99]
python3 "$E" copy-rows in.hwpx out.hwpx --table 0 --rows 1-2    # blank copies at the end of the table
python3 "$E" set-cell in.hwpx out.hwpx --table 0 --row 3 --col 1 --text "text"
python3 "$E" add-pic in.hwpx out.hwpx --table 0 --row 3 --col 0 --image photo.jpg --width 50
```

- Tables, rows, columns and pictures count from 0. x/y work only on floating pictures (`--inline no`);
  what they are measured from is set by `--hrel` and `--vrel`.
- `highlight` marks every match unless `--nth` is given. It does not find text that is split across
  different character styles; search for the pieces.
- For several edits, chain them through temporary files and keep the user's original.
- Close the document in Hancom first; on Windows an open file is locked.

For anything else, edit the zip of XML (`Contents/section*.xml`, `Contents/header.xml`) directly:
change only `hp:t` text nodes, keep every `hp:run`, its `charPrIDRef` and any inline controls, keep
`mimetype` as the first, uncompressed zip entry, and remove the `hp:linesegarray` of each paragraph
you changed so Hancom re-lays it out.

Afterwards run `hwpx_compare.py` against the pre-edit file and confirm only the intended content
changed. It does not report highlights or picture size and position; check those with
`hwpx_edit.py pics` or in the XML. Ask the user to look at the result in Hancom before it is submitted.
