-- One row per camera reading, keyed so that a repeated delivery changes nothing.
CREATE TABLE readings (
    device              text NOT NULL,
    captured_at         timestamptz NOT NULL,
    boots               integer NOT NULL,
    trigger             text NOT NULL,
    firmware            text NOT NULL,
    awake_ms            integer NOT NULL,
    join_ms             integer NOT NULL,
    cooldown_s          integer NOT NULL,
    tick_s              integer NOT NULL,
    rssi                smallint NOT NULL,
    retries             smallint NOT NULL,
    upload_failures     smallint NOT NULL,
    telemetry_failures  smallint NOT NULL,
    battery_mv          integer,
    battery_pct         real,
    changed             boolean,
    regions             smallint,
    occluded            boolean,
    baseline_age        integer,
    strongest           smallint,
    strongest_region    smallint,
    flip                boolean,
    extra               jsonb NOT NULL DEFAULT '{}',
    stored_at           timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (device, captured_at, boots)
);

-- Every message ingest could not use, with why.
CREATE TABLE rejected (
    id          bigserial PRIMARY KEY,
    received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    topic       text NOT NULL,
    reason      text NOT NULL,
    detail      text NOT NULL,
    payload     text NOT NULL
);
