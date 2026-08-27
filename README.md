# Intelligent Digital Launch Engine (I.D.L.E.)

> *"Wake up, daddy's home."* &mdash; Tony Stark Protocol

I.D.L.E. is an acoustic impulse and clap-detection workspace orchestrator. It listens for double claps (or single claps) on your microphone, synthesizes an Arc Reactor activation sound and voice feedback, and automatically launches your configured daily applications.

## Target Applications

1. **Antigravity** (`Antigravity.exe`)
2. **Zed Editor** (`Zed.exe`)
3. **Mozilla Firefox** (`firefox.exe`)
4. **YouTube Music** (`https://music.youtube.com`)
5. **Google Keep** (`https://keep.google.com`)

## Key Features

- **Acoustic Transient DSP**. Uses bandpass filtering (1.0 kHz to 4.5 kHz), crest factor analysis, and energy onset gradients to distinguish sharp claps from room noise, music, or speech.
- **Tony Stark Activation Sequence**. Synthesizes an Arc Reactor power-up frequency sweep and announces the activation quote via Windows SAPI speech.
- **Process Orchestration**. Staggers application launches and prevents duplicate process spawning.
- **Interactive Control Surfaces**.
  - Terminal HUD (`--hud`) with live ASCII VU meters, crest ratios, and hotkey controls.
  - Web Mission Control (`--web`) at `http://127.0.0.1:8765` with real-time WebSocket audio telemetry, visual oscilloscope, and Arc Reactor animation.
  - Background Daemon (`--daemon`) for low-resource headless background execution.

## Quick Start

### 1. Run Terminal HUD
```powershell
.\start_idle.bat
```
Or with python:
```powershell
.\.venv\Scripts\python.exe -m idle_engine.main --hud
```

### 2. Run Web Mission Control
```powershell
.\start_idle_web.bat
```
Or with python:
```powershell
.\.venv\Scripts\python.exe -m idle_engine.main --web
```
Navigate to `http://127.0.0.1:8765`.

### 3. Test Launch Sequence Immediately
```powershell
.\.venv\Scripts\python.exe -m idle_engine.main --test-launch
```

### 4. Calibrate Room Noise
```powershell
.\.venv\Scripts\python.exe -m idle_engine.main --calibrate
```

### 5. Run Automated Tests
```powershell
.\.venv\Scripts\pytest.exe
```

## Configuration

Settings are stored in `idle_config.yaml`. You can customize:
- Trigger pattern (`DOUBLE_CLAP` or `SINGLE_CLAP`)
- Sensitivity thresholds (peak threshold, crest threshold, rise ratio)
- Voice phrase, speech rate, and sound effects toggle
- Target application paths, launch arguments, and delays
