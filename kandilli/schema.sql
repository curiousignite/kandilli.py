CREATE TABLE IF NOT EXISTS earthquakes (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source            text NOT NULL CHECK (source IN ('afad', 'kandilli')),
    source_id         text NOT NULL,
    occurred_at       timestamptz NOT NULL,
    magnitude         numeric(3, 1) NOT NULL,
    magnitude_type    text NOT NULL,
    latitude          double precision NOT NULL,
    longitude         double precision NOT NULL,
    depth_km          double precision NOT NULL,
    location          text NOT NULL,
    -- Magnitude we last sent an alert for; NULL if no alert was sent for this row.
    alerted_magnitude numeric(3, 1),
    UNIQUE (source, source_id)
);

CREATE INDEX IF NOT EXISTS earthquakes_occurred_at_idx ON earthquakes (occurred_at DESC);
