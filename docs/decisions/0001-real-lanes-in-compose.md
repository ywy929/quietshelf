# 1. Real lanes in Compose

Date: 2026-11-29. Status: accepted.

## Context

A battery camera's frame and its readings travel by two different lanes. The frame goes through a signed upload into an object store. The readings go through a broker into a database. A storage event then starts the pipeline. Each hop fails in its own way: a refused signature, a lost reply, a broker that is down, an event delivered twice. Folded into one process, none of these can be shown.

## Decision

Each piece runs as its own Compose service:
- MinIO as the object store;
- Mosquitto as the broker;
- Postgres;
- the upload service;
- ingest;
- the pipeline;
- the read API;
- the camera simulator;
- the pages behind nginx.

The simulator plays only what cannot be real here: the camera's sensor, its battery, its Wi-Fi join and its clock. Its uploads and publishes are real traffic.

## Consequences

- Every failure is caused for real, and each has a test through the real service.
- There are more moving parts than a demo needs. The cost is one `docker compose up`.
