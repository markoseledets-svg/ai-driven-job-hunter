# UI & Design System Rules

## Anti-AI-Slop Constraints (STRICT)
- NO purple, violet, indigo, emerald, or neon cyan gradients anywhere.
- NO glowing blur blobs behind cards, headers, or buttons.
- NO heavy drop shadows or overly rounded `rounded-3xl` floating cards.
- NO generic dark-mode cyber/matrix aesthetics.

## Visual Direction
- Aesthetic: Clean, utilitarian, high-craft minimalism (Stripe Status / Linear / Vercel style).
- Theme: Light mode by default.
  - Page background: `#FAFAFA`
  - Card / Surface: `#FFFFFF`
  - Borders: crisp 1px `#E4E4E7` (use borders for hierarchy, NOT shadows)
  - Primary Text: `#09090B`
  - Muted Text: `#71717A`
  - Primary Button / Accent: `#18181B` (monochrome dark) with `#FFFFFF` text
  - Subtle Secondary Accent: `#2563EB` (only for active tabs/links, sparingly)
  - Status Indicators (small dots/pills only, no neon): `#16A34A` (operational), `#D97706` (degraded), `#71717A` (idle)

## Typography & Layout
- Font: `Inter` (loaded via Google Fonts or system sans fallback).
- Use `tabular-nums` (`font-variant-numeric: tabular-nums`) on ALL metrics, durations, percentages, and scores.
- Dense, purposeful spacing (`p-4` or `p-5`, `gap-3` or `gap-4`, `rounded-lg` max).
- Clean responsive layout (`max-w-5xl mx-auto` for public demo, full-width sidebar layout for admin).