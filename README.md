# quietshelf

A battery camera watches a shop shelf and answers one question: is it stocked? Faces are covered before any person or any model sees the frame.

The shop, Larder & Loaf on Harbour Street, is invented, and so is the shelf: a simulator draws it, people included, and plays the camera, its battery and its faults. Everything after the camera is real: a signed upload into an object store's quarantine zone, a broker for the camera's signed readings, ingest into Postgres, a pipeline that turns the frame upright, covers faces and judges the shelf, and a dashboard that only ever sees the masked copy.

![The dashboard](docs/screenshots/dashboard.png)

## Run it

```sh
docker compose up --build
```

Then open http://127.0.0.1:8560. Everything listens on 127.0.0.1 only. The demo camera runs with no rest between frames and a frame a minute, so a masked frame and its verdict appear within seconds of a clean start.

- **http://127.0.0.1:8560**: the dashboard. Per camera: the latest masked frame and when it was taken, the verdict with how sure it is and why, battery, signal, the camera's timing, and a timeline of changes and verdicts.
- **http://127.0.0.1:8560/floor**: the floor. Change what the camera sees, wave at it, cut its power, write its installer tag, break its network, drift its clock, swap its hardware, and read its serial log.

## What it does

**The camera.** It sleeps until motion or its timer wakes it, then runs one pass from the top, as the firmware did:

1. **Capture, then check.** It takes one frame and compares it with the frame it took at power-on: a 16×12 grid, a region changed when its brightness moves by more than 18 or its spread by more than 14, and more than 60% changed means something is in front of the lens. All of this happens before any network.
2. **Join and upload.** It asks the upload service for a slot and posts the frame straight into the store.
3. **Report and rest.** It publishes one signed reading, then sleeps: a rest after a frame, with motion ignored, or armed for motion and the next timer frame.

The timer runs only from 08:00 to 22:30. Motion at the moment a rest ends is a blip, not a frame. Every failure ends in sleep, and a lost frame is counted.

**Two lanes.**
- **The frame.** The upload service checks the camera's HMAC, with a ±300 s window, and hands back a signed form for exactly one new object. The server picks the object's name, and the form binds the content type, the capture metadata and the size.
- **The readings.** Each reading is signed with the camera's own Ed25519 key. Ingest stores it once, keyed by camera, capture time and boot count. Anything it cannot use is kept, with its reason, in a table of rejected messages.

**The pipeline.** Every object written to the store raises an event, the pipeline's own writes included, and a filter in the code lets only raw frames through. For each raw frame it:

1. turns the frame upright (the mount lays the scene on its side);
2. finds faces and covers each with a solid black box, 1.75 times the face and lifted for hair;
3. writes the masked copy to the redacted zone. **This is its first write:** any failure before it leaves nothing published and the raw where it was;
4. asks the vision step how much of the shelf is bare, showing it only the masked copy;
5. derives the state from fixed lines: 20% or less is stocked, 80% or more is empty, and between is partial. A failed vision step gives "could not judge", and the image still shows;
6. writes the verdict beside the image, then deletes the raw.

The vision step is a local estimator by default. With `ANTHROPIC_API_KEY` set, it is Claude, which sees only the masked frame and must answer in a fixed shape.

**The dashboard.** The read broker signs 60-second links to masked frames and their verdicts, and nothing else. It builds each name itself and never signs one it was given. nginx serves only the redacted zone, so a signed link to anything else is refused there too.

## The privacy promise, exactly

No face **known to the detector** is ever published, stored outside quarantine, or shown to the vision step.

A face the detector misses is published unmasked, as in the system this is modelled on, and nothing notices. The floor has two such scenes:
- a person leaning, with the head on its side;
- a person at the edge of the frame, more than half out of it.

![A missed face, published unmasked](docs/screenshots/missed-face.png)

On the simulator's own drawn scenes, measured over 20 seeds each:

| Scene | Missed |
| --- | --- |
| `person` | 0% |
| `person-passing` | 0% |
| `person-leaning` | 100% |
| `person-edge` | 100% |

That measures this detector on these drawings and nothing else. The repository has no photographs of people.

## Additions

These go beyond the system this is modelled on:

- **Uploads:** a 2 MB cap bound into the signed form, and a nonce that stops a signed request being replayed inside its window.
- **Readings:** signed per message, so the camera's readings cannot be forged by anyone who can reach the broker. Nothing is dropped as unknown without a counted rejection, and fields ingest does not know are kept.
- **No head-of-line blocking:** a frame that fails is left to a sweep every 30 s, so it cannot hold back the frames behind it.
- **Quarantine cleans itself:** it is cleared after a day. A frame that keeps failing for ten minutes is moved aside inside quarantine, where the same rule clears it.
- **The read broker** checks that a frame exists before signing, picks the last frame captured rather than the last written, and has a second wall in nginx.
- **Change check:** an occluded frame keeps the last changed state. The original reset it.
- **The floor page and the simulator.**

## Limits

- **A drawn shop.** The scene detector finds the simulator's drawn heads. It is not a face detector for photographs, and none ships; the detector is pluggable.
- **The local estimator knows this shop's layout and colours.** It is a stand-in for a vision model. A dimmed frame reads as "no shelf in view" at low confidence.
- **Battery figures are the original's budget, never measured at a real duty cycle,** with a straight-line voltage curve.
- **The camera's local phase is shorter than measured,** 3 s against 5–8 s. Its network calls carry fixed costs, so a good cycle's network phase falls inside the measured 10–60 s.
- **The camera's clock runs ahead.** A cycle's simulated time can run ahead of real time, so the serial log can show a line stamped earlier than the one above it: a wave that arrived while the camera was still, by its own clock, mid-cycle.
- **No alerts on stock state.** The original had none either. The dashboard is where it shows.

## Before publishing

- **Turn the floor off.** Set `QUIETSHELF_FLOOR: "off"` for the `camera` service. The floor can then be watched but not changed.
- **Replace the demo secrets** in `compose.yaml`: the store's password, the device secret and the pipeline token.
- **Set the public address.** On anything but this machine, set `QUIETSHELF_PUBLIC_STORE` for the `api` service to the address viewers use, since links are signed for it.
- **Leak check.** `scripts/install-hooks.sh` installs a pre-push hook that runs `scripts/leak_check.py` over what is pushed. The word list lives outside the repository (`$QUIETSHELF_LEAK_WORDS_FILE` or `~/.config/quietshelf/leak-words.txt`). CI reads it from the `QUIETSHELF_LEAK_WORDS` secret.

## Development

```sh
uv sync && (cd ui && npm ci)
scripts/gate.sh                 # lint, types, unit and database tests, pages, leak check
uv run pytest -m e2e            # through a real store, broker and Postgres (Docker)
uv run pytest -m stack          # against `docker compose up`
```

The choices that shaped the build are in [`docs/decisions/`](docs/decisions/).

## Screens

| | |
| --- | --- |
| ![A masked face](docs/screenshots/masked-face.png) | ![On a phone](docs/screenshots/dashboard-phone.png) |
| ![The floor](docs/screenshots/floor.png) | |

## Licence

MIT.
