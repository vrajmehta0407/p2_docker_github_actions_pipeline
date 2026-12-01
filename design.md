# Design: Shipyard

## Concept
A Pinterest-style board for your release pipeline. Each stage, run, image tag and secret is a pin you can scan and filter.

## Palette
| Role | Name | Hex |
|------|------|-----|
| Main 1 | Cobalt | `#1D3CFF` |
| Main 2 | Butter | `#FFE8A3` |
| Out-of-the-box accent | Hot Magenta | `#FF3D9A` |
| Support | Periwinkle / Cream | `#D6DDFF` / `#FFFDF5` |

Cobalt is structure, butter is warmth, magenta marks actions and rollback only.

## Typography
Unbounded (headings, weights 500/700) with DM Sans for body. Scale: 12 / 14 / 16 / 22 / 35. Sentence case.

## Layout
- Sticky header: logo, search, "Run workflow".
- Chips: all, pipeline, docker, aws, safety.
- Masonry grid: 4 / 2 / 1 columns, 28px pin radius, uneven heights.

## Components
Hero pin, stage list, deploy-time bar chart, code pin (Dockerfile, YAML), run history rows, secrets checklist, rollback button.

## Interaction
Chip filter, live search, hover lift (respects reduced motion), buttons that show a queued state.

## Accessibility
Visible focus, 4.5:1 text contrast, dark mode via `prefers-color-scheme`, status never shown by color alone ("passed", "failed at test").
