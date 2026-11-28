# 2. A drawn shop and a scene detector, no photographs

Date: 2026-11-29. Status: accepted.

## Context

Masking faces needs faces. Photographs of real people do not belong in a public repository, and synthetic faces still look like people.

## Decision

The simulator draws the shelf and its people. A head is a skin-toned oval with two dark eyes, and the renderer returns every head's true box. The default detector finds these drawn heads. Like the original's models, it knows only upright faces, so on the raw frame, which the mount lays on its side, it finds nothing until the frame is turned. Two scenes draw heads it misses: one on its side, and one more than half out of frame.

## Consequences

- The tests know exactly where every face is, and can prove each found one is black in what is published.
- The miss rate is measured on these drawings only, and the README says that is all it measures.
- The detector is pluggable, but no detector for photographs ships.
