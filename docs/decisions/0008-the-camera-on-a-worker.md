# 8. The camera on a worker, its clock simulated

Date: 2026-11-29. Status: accepted.

## Context

The camera's cycle includes waits that are part of its behaviour: a 30 s join timeout, and retries after 2, 4, 8 and 16 s. Sleeping through them in real time would make the demo crawl and the tests slow. Its API must also answer while a cycle waits on the network.

## Decision

- **Accounted, not slept:** the camera's time is the host's clock, and the waits inside a cycle are added to it. A cycle ends at a simulated time that can be tens of seconds ahead of real time. The camera sleeps from then, and motion before then is ignored, as it would be while the chip is still awake.
- **One worker owns the camera.** The API queues each input, stamped with the moment it arrived, and serves the camera's state from a snapshot the worker refreshes after every step.

## Consequences

- The tests run whole days in milliseconds, on the same code the demo runs.
- The serial log is in the order things happened to the camera. A line can carry an earlier clock than the line above it, and the README says why.
