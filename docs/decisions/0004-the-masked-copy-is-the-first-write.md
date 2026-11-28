# 4. The masked copy is the first write

Date: 2026-11-29. Status: accepted.

## Context

A raw frame may hold a face. The promise is that nothing leaves quarantine except through the mask. The original kept that promise by the order of its steps, and never tested the order.

## Decision

For each raw frame, one function runs, in order:
1. get;
2. decode;
3. turn upright;
4. detect;
5. mask;
6. encode;
7. write the masked copy;
8. judge it;
9. write the verdict;
10. delete the raw.

Nothing is written before step 7. The vision step is handed only the bytes written at step 7.

## Consequences

- A crash at any step before the masked write leaves the store untouched and the raw in quarantine to be tried again. A test injects a crash at each of the six steps and checks that nothing was written.
- A failed vision step degrades the verdict to "could not judge" and never withholds the image.
