# 5. Signed links to the redacted zone only

Date: 2026-11-29. Status: accepted.

## Context

The dashboard needs the masked frame and its verdict. The store holds raw frames as well. A link to a raw frame, signed by mistake or by a leaked key, would undo the mask.

## Decision

- **The read broker** takes a camera, a day and a frame's own name, checks each part, and builds the redacted name itself. It never signs a name it was given. It checks that the object exists before signing, and its links last 60 seconds.
- **nginx** proxies `GET` only, under `/shelf/redacted/`, keeping the Host header that the signature covers. Every other path under `/shelf` is not found, whether it is signed or not.

## Consequences

- A stack test signs quarantine and poison names with the demo stack's own credentials and gets 404 at the pages.
- A link minted for a viewer is only valid at the address it was signed for, so a remote demo needs its public address set.
