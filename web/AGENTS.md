# GNM Body Fit Web (`web/`)

## Stack & Verification
- **Framework**: Vite + React 19 + TypeScript (`strict: true`) + Tailwind CSS v4 + Vitest.
- **Single verification command**: `npm run check` (runs `tsc --noEmit && vitest run && vite build`).
- **Stage binary assets before dev/build**: from repo root run `.venv/bin/python scripts/gnm_web_assets.py`.
- **Regenerate offline voice prompts**: from repo root run `PYTHONPATH=scripts uv run --with edge-tts python scripts/gnm_voice_clips.py`.

## Directory Boundaries
- `src/data/`: Pure data-driven schemas (`measurements.ts`, `i18n.ts`). Adding future measurements (20–150+) should require data updates here, not UI rewrites.
- `src/engine/`: Typed bridge to Web Workers (`public/engine/fit.mjs`, `photo.mjs`), 3D WebGL + Canvas 2D renderer (`viewer3d.ts`), offline audio/voice player (`audio.ts`), GLB/OBJ/CSV/JSON exporters (`export.ts`), and Canvas PNG share card generator (`shareCard.ts`).
- `src/components/`: Reusable stateless UI primitives and modals.
- `src/screens/`: Top-level Phase 1 screens (`LandingScreen`, `CaptureScreen`, `ExplorerScreen`).

## Design & Privacy Guardrails
- **Dual Theme**: Light = Atelier Porcelain (`#F2EFE9` / `#C4452C`), Dark = Optical Darkroom (`#131416` / `#E5A035`). Never hardcode raw light/dark colors inside components; always use CSS variables from `src/styles/tokens.css`.
- **Zero Uploads / Zero External Runtime Requests**: Never load remote fonts, analytics, or external CDNs at runtime. All voice prompts live offline under `public/audio/`.
- **Phase 1 Restraint**: Keep Explorer UI uncluttered (1 zone tab row for the current 19 measurements). Advanced 100+ search/pack filters remain schema-ready in `src/data/measurements.ts`.
