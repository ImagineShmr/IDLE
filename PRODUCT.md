# Product

## Register

product

## Users
Windows developers and power users who open the same core workspace (editor, browser, installed PWAs, notes, music) every session and want a fast, quiet way to trigger it by clapping or speaking a keyword instead of launching apps manually.

## Product Purpose
I.D.L.E. (Intelligent Digital Launch Engine) is a native Windows desktop orchestrator built in Blood Lang with a minimal Win32 shim. Moving from a Terminal HUD to a native Windows app keeps the engine light in the system tray while giving clear, glanceable controls for live acoustic detection, workspace app curation (preserving Zed sessions and preferring installed PWAs), room calibration, and logon autostart.

## Brand Personality
Quiet, precise, tactile. Inspired by restrained desktop tools (Linear, Raycast) rather than flashy dashboard apps. Every control should earn its space and disappear into the user's daily desk routine.

## Anti-references
- Sci-fi or JARVIS glow, dark neon cyan HUDs, animated energy rings, or gimmicky audio visualizers
- Generic SaaS card grids with hero metrics, gradient accents, or decorative glassmorphism
- Cluttered Windows control panels or noisy modal-heavy workflows

## Design Principles
1. **Glanceable state over dashboards**: Show whether the mic is listening, which trigger mode is active, and how many workspace apps are running within one second.
2. **Inline over modal**: Stage app additions/removals and confirm changes inline; avoid interrupting users with modal dialogs when a clear bar or drawer works.
3. **Calm precision**: Reserve color for semantic state (listening, waiting for mic, cooldown, peak threshold clip); keep chrome neutral and unobtrusive.
4. **Desktop-first familiarity**: Standard Windows chrome (title bar controls, compact side rail, system tray popover), full keyboard reachability, and crisp contrast.
5. **Respect user context**: Never hide failures (missing mic, unmatched executable) behind vague icons; show concise state and the next actionable step.

## Accessibility & Inclusion
- Meet WCAG AA contrast (at least 4.5:1 for body and label text, 3:1 for large text and UI controls) in daylight desk environments.
- Communicate engine state with text and shape/icon changes alongside color (never color alone).
- Support keyboard navigation across views, toggles, and trigger controls, and respect Windows reduced-motion preferences (150-250 ms state transitions only).
