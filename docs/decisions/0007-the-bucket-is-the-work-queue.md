# 7. The bucket is the work queue

Date: 2026-11-29. Status: accepted.

## Context

The original kept no record of processed frames. A raw frame in quarantine was work to do, and deleting it marked the work done. Its trigger fired for every object written, its own outputs included.

## Decision

- **The work queue:** the raw frame in quarantine. A duplicate event finds it gone and is acknowledged.
- **Events:**
  - MinIO notifies the pipeline by webhook for every object created, with no prefix filter;
  - a filter in the code passes only four-segment `quarantine/` names from known cameras;
  - the webhook acknowledges every event, so one failing frame cannot hold back the queue behind it.
- **The sweep:** every 30 s it lists quarantine and processes any frame older than 30 s. This covers lost events, outages and failed frames.
- **Poison:** a frame that has failed five times across ten minutes moves to `quarantine/poison/`. It is still private, and the filter never takes it for work.
- **Lifecycle:** a rule clears quarantine after a day.

## Consequences

- Nothing in quarantine lives longer than a day, poison included.
- A frame whose event was lost waits up to a minute for the sweep.
- Failure counts live in memory. A frame that crashes the process is retried until the one-day rule removes it.
