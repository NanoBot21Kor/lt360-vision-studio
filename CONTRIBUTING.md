# Contributing to LT360 Vision Studio

Thanks for your interest in improving **LT360 Vision Studio**! Every contribution is welcome — whether it is a bug report, a translation tweak, or support for another DeepCool LCD cooler.

## Ways to Help

- **Report a bug or suggest a feature:** open an issue in **GitHub Issues** using the provided templates and attach the relevant excerpt from `lt360.log` (remove any serial numbers if you prefer).
- **Improve or add UI translations:** all editor strings live inside the `I18N` dictionary in `lt360/editor.html` (`en`, `ru`, `zh`, `de`, `es`). Keep the exact same key set across every language.
- **Support other DeepCool LCD models:** if you have another USB LCD cooler (`MYSTIQUE`, `LD360`, `LP360`, etc.), share its `VID`/`PID`, endpoint layout, and packet captures via **GitHub Discussions** or a Pull Request.

## Guidelines

1. Keep `config.json`, `lt360.log`, `libs/`, `media/`, and `fonts/` untracked (`.gitignore` already excludes them).
2. Avoid introducing external CDN dependencies in `lt360/editor.html` — the editor must work 100% offline.
3. Preserve UTF-8 **with BOM** encoding for `scripts/*.ps1` files so Windows PowerShell 5.1 parses Cyrillic text properly.
4. Test your changes locally (`py -3 -m py_compile` and a quick run on an alternate port with `--port 18549 --no-tray`) before opening a Pull Request.
