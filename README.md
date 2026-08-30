# Intelligent Digital Launch Engine (I.D.L.E.)

I.D.L.E. is a local, dual-trigger workspace orchestrator for Windows. It monitors your microphone in the background and silently launches your workspace tools whenever you **clap your hands** or speak a **voice keyword** (*"wake up"*, *"les gro"*).

---

## Workspace Applications

By default, I.D.L.E. ships with a sample 5-app developer setup (used as an example preset):

1. **Antigravity** (`Antigravity.exe`) &mdash; Opens full screen in your workspace directory
2. **Zed Editor** (`Zed.exe`) &mdash; Opens full screen in your workspace directory
3. **Mozilla Firefox** (`firefox.exe`) &mdash; Opens maximized
4. **YouTube Music** (`https://music.youtube.com`) &mdash; Standalone Chrome/Edge PWA window
5. **Google Keep** (`https://keep.google.com`) &mdash; Standalone Chrome/Edge PWA window

> **Note**: The default 5 applications are just sample preferences. You can customize, replace, or add any installed desktop application or web URL on your PC.

---

## How to Configure Your Applications

You can configure your workspace applications in three ways:

### 1. In-HUD Interactive Application Selector (Recommended)
While running `idlex`, press **`[A]`** to open the full application selector:
- **`[↑] / [↓]` Arrow Keys** &mdash; Scroll up and down through all 40+ installed applications on your PC.
- **`[SPACE]`** &mdash; Select / unselect application checkbox (`[X] ENABLED` vs `[ ] (OFF)`).
- **`[ENTER]`** &mdash; Confirm, save, and rewrite `idle_config.yaml` with your selected apps.
- **`[TAB]`** &mdash; Filter by category (*Developer / IDE*, *Web Browser*, *Communication*, *Productivity & Office*, *Design & Media*).
- **`[ESC]` or `[A]`** &mdash; Return to the live dashboard.

### 2. Command Line Interface (CLI)
You can manage apps directly from any terminal:
```powershell
idlex --scan-apps                    # Scan PC and list all discovered installed applications
idlex --list-apps                    # Display currently configured workspace applications
idlex --add-app "Postman"            # Auto-discover and add an installed app by name
idlex --add-app "Discord"            # Auto-discover and add Discord
idlex --add-app Spotify "https://open.spotify.com"  # Add a custom web URL / PWA
idlex --remove-app "Postman"         # Remove an application from your workspace
idlex --enable-app "Discord"         # Enable a configured app
idlex --disable-app "Discord"        # Disable a configured app without deleting it
```

### 3. Manual Configuration (`idle_config.yaml`)
You can directly edit [`idle_config.yaml`](idle_config.yaml) in the project root:
```yaml
apps:
- name: Visual Studio Code
  target: C:\Users\<YourUser>\AppData\Local\Programs\Microsoft VS Code\Code.exe
  app_type: EXECUTABLE
  args: ["C:\\MyProject"]
  enabled: true
  delay_ms: 250
  process_match: Code.exe
  working_directory: C:\MyProject
  maximize: true

- name: Spotify Web
  target: C:\Program Files\Google\Chrome\Application\chrome.exe
  app_type: EXECUTABLE
  args:
  - --app=https://open.spotify.com
  - --start-maximized
  enabled: true
  delay_ms: 300
  process_match: null
  maximize: true
```

---

## How to Run

### Start the Interactive HUD
You can open any terminal (PowerShell, Command Prompt, Windows Terminal) from any folder on your computer and run:
```powershell
idlex
```
*(Or double-click `start_idle.bat`)*

### Interactive HUD Controls
| Hotkey | Action |
| :--- | :--- |
| **`[A]`** | **Application Selector** &mdash; Interactive scrollable checklist to pick and save workspace apps. |
| **`[M]`** | **Toggle Trigger Mode** &mdash; Switch between `HYBRID`, `VOICE_ONLY` (Coffee Shop), and `CLAP_ONLY`. |
| **`[T]`** | **Test Launch** &mdash; Triggers workspace launch sequence immediately. |
| **`[C]`** | **Calibrate** &mdash; Measures room ambient background noise for 1.5s and auto-tunes sensitivity. |
| **`[P]`** | **Toggle Pattern** &mdash; Switches between `DOUBLE_CLAP` and `SINGLE_CLAP` modes. |
| **`[R]`** | **Reset Apps** &mdash; Clears session guard to re-arm all apps for the next trigger. |
| **`[+]` / `[-]`** | **Adjust Sensitivity** &mdash; Raises or lowers impulse trigger threshold in real time. |
| **`[↑]` / `[↓]`** | **Scroll Log** &mdash; Scrolls through the event stream and telemetry logs. |
| **`[Q]`** | **Quit** &mdash; Exits cleanly. |

---

## Trigger Modes & Coffee Shop Support

| Mode | Description |
| :--- | :--- |
| **`HYBRID`** (Default) | Listens for **both** Hand Claps and Voice Keywords simultaneously. |
| **`VOICE_ONLY`** (Coffee Shop) | Suppresses acoustic claps. Only responds to spoken keywords (*"wake up"*, *"les gro"*). |
| **`CLAP_ONLY`** | Pauses speech recognition. Only responds to acoustic hand claps. |

To switch modes from the command line:
```powershell
idlex --mode VOICE_ONLY
```

---

## Windows Boot Autostart

To automatically launch I.D.L.E. when your computer turns on:
- Double-click `enable_autostart.bat`, or run:
```powershell
idlex --autostart
```
To disable autostart:
- Double-click `disable_autostart.bat`, or run:
```powershell
idlex --remove-autostart
```

---

## Running Automated Tests
```powershell
pytest
```
All 19 unit tests cover acoustic DSP, voice keywords, app discovery, launcher idempotency, and configuration persistence.
