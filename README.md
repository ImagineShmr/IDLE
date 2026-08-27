# Intelligent Digital Launch Engine (I.D.L.E.)

> *"Wake up, daddy's home."* &mdash; Tony Stark Protocol

I.D.L.E. is an acoustic impulse and clap-detection workspace orchestrator for Windows. It listens for claps on your microphone, synthesizes an Arc Reactor sound effect alongside the voice feedback, and automatically launches your configured workspace applications.

## Target Applications

1. **Antigravity** (`Antigravity.exe`)
2. **Zed Editor** (`Zed.exe`)
3. **Mozilla Firefox** (`firefox.exe`)
4. **YouTube Music** (`https://music.youtube.com`)
5. **Google Keep** (`https://keep.google.com`)

## How to Run

### Start the Engine
Double click `start_idle.bat` or run:
```powershell
.\start_idle.bat
```

Once running in your terminal, simply clap your hands twice (or once in single-clap mode). The engine immediately triggers the voice announcement and launches all five applications.

### Interactive Terminal Hotkeys
| Key | Action |
| :--- | :--- |
| **`[T]`** | **Test Launch** &mdash; Triggers voice sequence and launches all apps immediately. |
| **`[C]`** | **Calibrate** &mdash; Measures room ambient background noise for 1.5s and auto-tunes sensitivity. |
| **`[P]`** | **Toggle Pattern** &mdash; Switches between `DOUBLE_CLAP` and `SINGLE_CLAP` modes. |
| **`[+]` / `[-]`** | **Adjust Sensitivity** &mdash; Raises or lowers clap trigger threshold in real-time. |
| **`[↑]` / `[↓]`** | **Scroll Log** &mdash; Scrolls through the entire event telemetry stream. |
| **`[Q]`** | **Quit** &mdash; Exits cleanly. |

### Background Daemon Mode (No Terminal UI)
If you prefer running in the background without a HUD interface:
```powershell
.\.venv\Scripts\python.exe -m idle_engine.main --daemon
```

## Running Automated Tests
```powershell
.\.venv\Scripts\pytest.exe
```
