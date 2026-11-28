# 6. Per-message signatures on telemetry

Date: 2026-11-29. Status: accepted.

## Context

The original authenticated its readings with a token for a hosted broker. Here the broker is local and anonymous inside the Compose network.

## Decision

Each reading is the camera's telemetry plus an Ed25519 signature over its canonical JSON (sorted keys, no spaces). The camera makes its key on first start, on a volume only it mounts, and publishes the public half to a folder ingest reads. Ingest:
- learns new cameras from that folder;
- never swaps a known camera's key;
- verifies each message before validating it;
- stores a reading once, by camera, capture time and boot count;
- keeps every message it cannot use, with its reason.

## Consequences

- A reading altered after signing, or signed by anyone else, is rejected on the record.
- No message a sender can craft stops ingest: a malformed one is rejected, not left to be redelivered for ever.
- The canonical form is Python's `json.dumps` with sorted keys. Another language would have to match it.
