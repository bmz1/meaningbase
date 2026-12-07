CREATE DATABASE IF NOT EXISTS sample_airline_events;

-- Read-only ClickHouse user for governed query execution
CREATE USER IF NOT EXISTS ch_readonly
    IDENTIFIED WITH sha256_password BY 'ch_readonly_pass'
    SETTINGS readonly = 1;

-- B2B2B Exposed OLAP table (mode: direct -> airline_org_id)
CREATE TABLE IF NOT EXISTS sample_airline_events.flight_delay_events (
    event_id UUID,
    airline_org_id LowCardinality(String),
    flight_number LowCardinality(String),
    origin_airport LowCardinality(String),
    dest_airport LowCardinality(String),
    delay_minutes Int32,
    delay_reason LowCardinality(String),
    cabin_impacted LowCardinality(String),
    event_ts DateTime
) ENGINE = MergeTree()
PARTITION BY toYYYYMM(event_ts)
ORDER BY (airline_org_id, event_ts, flight_number);

-- Internal-only ClickHouse table (audience: internal_only, blocked in B2B2B!)
CREATE TABLE IF NOT EXISTS sample_airline_events.internal_platform_usage_events (
    event_id UUID,
    airline_org_id LowCardinality(String),
    query_cost_micros UInt64,
    tokens_consumed UInt32,
    event_ts DateTime
) ENGINE = MergeTree()
PARTITION BY toYYYYMM(event_ts)
ORDER BY (event_ts, airline_org_id);

INSERT INTO sample_airline_events.flight_delay_events VALUES
    (generateUUIDv4(), 'skyline_air', 'SK101', 'JFK', 'FRA', 42, 'WEATHER', 'FIRST', '2026-12-10 13:30:00'),
    (generateUUIDv4(), 'skyline_air', 'SK101', 'JFK', 'FRA', 48, 'ATC', 'FIRST', '2026-12-10 14:00:00'),
    (generateUUIDv4(), 'skyline_air', 'SK105', 'ORD', 'FRA', 5, 'NONE', 'ECONOMY', '2026-12-11 09:45:00'),
    (generateUUIDv4(), 'nordic_wings', 'NW401', 'ARN', 'LHR', 35, 'DEICING', 'FIRST', '2026-12-10 09:15:00'),
    (generateUUIDv4(), 'nordic_wings', 'NW502', 'LHR', 'JFK', 12, 'CREW', 'BUSINESS', '2026-12-10 10:00:00');

INSERT INTO sample_airline_events.internal_platform_usage_events VALUES
    (generateUUIDv4(), 'skyline_air', 14200, 1850, '2026-12-10 14:05:00'),
    (generateUUIDv4(), 'nordic_wings', 9800, 1210, '2026-12-10 10:10:00');

GRANT SELECT ON sample_airline_events.* TO ch_readonly;
