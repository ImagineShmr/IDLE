# AGENTS.md

This is a **public repository**. Every commit and pushed file is visible to everyone.

## About I.D.L.E.

I.D.L.E. (**Intelligent Digital Launch Engine**) is a native Windows workspace orchestrator written in Blood Lang (`0.0.26`) with a minimal Win32 C shim (`native/idle_win32.c`). It monitors your microphone in the background and launches your configured desktop apps and installed PWAs whenever you clap your hands or speak a voice keyword, providing an interactive Terminal HUD, CLI app manager, room calibration, and Windows boot autostart.

## Public-Repo & Sensitive-Info Gate

Before staging, committing, or pushing, inspect `git status` and `git diff --cached` and keep all secrets and machine-specific data out of git:

- Keep credentials, tokens, API keys, passwords, private keys, `.env` files, email addresses, and browser profile IDs out of commits, tests, docs, and examples.
- Keep your real PC config (`idle_config.yaml`) and all local machine directory paths (e.g. `C:\Users\<name>\...`, `C:\<Projects>\<Repo>\...`) out of git; sanitized example configs with placeholders (like `idle_config.example.yaml` using `<Username>` / `C:\MyProject`) are fine.
- Keep machine-specific runtime files (`.idle_session.json`, `PowerShell/`, `WindowsPowerShell/`, `.agents/`) out of commits; use environment variables (`%USERPROFILE%`, `%LOCALAPPDATA%`, `%~dp0`) or placeholders instead.
- If a staged diff or existing tracked file appears to contain sensitive info, stop and report the exact file and line before pushing.

## Project Notes (Blood Lang)

- This repo is a native Windows Blood (`0.0.26`) package with a Win32 C shim in `native/idle_win32.c` (`package.blood`).
- Build and verify with `.\build.ps1`, `blood check`, `blood test`, and `blood lint` (run `blood guide` / `blood guide std` for Blood syntax and stdlib signatures).
- Use `std.path.join_in(.Windows, ...)` and `std.path.parent_in(.Windows, ...)` for Windows paths (`std.path.join` / `std.path.parent` are POSIX-only on every host).
- Preserve Zed's session by launching `Zed.exe` with no repo directory argument (do not pass `IDLE_ROOT`).
- Prefer already-installed PWAs (`Chrome Apps`, `Edge Apps`, `Brave Apps`, `Firefox Web Apps`, Desktop `.lnk`) over generic browser `--app=<url>` launches.
