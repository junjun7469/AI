# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

AI湯守 (AI Yumori) — a **demo prototype** (TOJISM Inc.) that visualizes hot-spring water monitoring (temperature / pH / flow) for a ryokan. All values are **simulated**; there are no real sensors, DB, auth, or multi-facility support. The audience includes non-engineers (see `使い方.md`) and English-speaking startup-program judges.

## Commands

```
python3 server.py            # Python 3.9+, stdlib only — no install step
# → http://127.0.0.1:8765/   (PORT env var overrides config.json "port")
```

- macOS double-click launcher: `起動.command` (runs server.py and opens the browser).
- `ANTHROPIC_API_KEY` is read from the environment or from an uncommitted `.env` in the repo root. Without it, alerts use template text — the demo never stops.
- There are no tests, linter, or build step. The frontend is plain HTML/CSS/JS with no external libraries. Verify changes by running the server and triggering scenarios from the UI (or `curl -X POST -d '{"name":"flow_drop"}' localhost:8765/api/scenario`, `curl -X POST localhost:8765/api/reset`).
- `config.json` is loaded once at startup — restart the server after editing it.

## Architecture

Everything is driven by `config.json`: metrics (normal range, baseline, noise, chart bounds, labels ja/en), anomaly scenarios, facility/company text, model name, timing. The frontend builds cards, charts, and scenario buttons dynamically from `/api/state`, so adding a metric or scenario is usually a config-only change (the AI prompt and fallback text are also metric-generic).

**server.py** (single file, in-memory global `STATE` guarded by `LOCK`):
- `sim_loop` calls `tick()` every `interval_sec`. Each metric moves toward its target (scenario target or baseline) with Gaussian noise.
- Anomaly detection is a plain range check: an alert fires after **2 consecutive** out-of-range ticks; it is marked resolved when the value returns in range. Max 20 alerts kept.
- On a new alert, a background thread calls the Claude Messages API via raw `urllib` (no SDK), expecting a JSON `{"ja","en"}` reply. Any failure falls back to `fallback_text()`. AI calls are rate-limited per metric by `alert_ai_cooldown_sec`; within the cooldown, template text is used.
- Alert lifecycle in STATE: `status: "generating"` → `"done"` with `source: "ai" | "fallback"` (+ `error` class name).
- HTTP: `GET /api/state` (full snapshot), `POST /api/scenario {name}` (same-metric scenarios replace each other), `POST /api/reset`, static files from `static/` with path-traversal check. Binds to `127.0.0.1` only by design.
- `main()` pre-runs 60 ticks and backdates them so charts have history at startup.

**static/app.js** polls `/api/state` every 2s and re-renders; charts are hand-drawn on `<canvas>`. All text (including AI output) is inserted via `textContent` — keep it that way.

## Project rules (from README — must follow)

- Never remove the "DEMO / SIMULATED DATA" banner while data is simulated.
- Do not write non-existent figures or achievements (accuracy, track record, data volume, customers). "日本一" is expressed only as a goal/vision.
- AI explanations must be grounded only in the numbers passed in and must not assert causes — enforced by `SYSTEM_PROMPT` in `server.py`. Preserve these constraints when editing the prompt.
- Normal ranges in `config.json` are demo placeholders, not official standards; facility names are fictional.
- UI text is bilingual (Japanese + plain English); keep both when adding user-facing text.
