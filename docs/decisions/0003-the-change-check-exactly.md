# 3. The change check exactly as the firmware's

Date: 2026-11-29. Status: accepted.

## Context

The camera labels each frame changed, unchanged or occluded before any network. The label goes into the telemetry; it is never a gate.

## Decision

The check is reproduced as the firmware ran it:
- a 16×12 grid over the frame as it arrives;
- every second pixel sampled;
- per region, the mean and the spread, each kept as one byte;
- a region has changed when its mean moves by more than 18 or its spread by more than 14;
- more than 60% of regions changed means occluded.

The baseline is the first frame after power-on, kept as 384 bytes.

One change from the original: an occluded frame keeps the last changed state, where the original reset it. Someone standing in front of an emptied shelf has not restocked it.

## Consequences

- With the shelf filling most of the frame, an emptied shelf would sit on the 60% line. The drawn shop has three rows of tins, not four, so that an emptied shelf reads as changed and raises the flip.
- Dimmed lights change every region, which reads as occluded. That is by design, since the baseline is fixed, and a test pins it.
