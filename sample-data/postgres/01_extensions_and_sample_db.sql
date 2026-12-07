-- ============================================================================
-- 1. Enable extensions on the internal semantic_ontology database
-- ============================================================================
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ============================================================================
-- 2. Create read-only role and sample_airline target database (B2B2B + Internal)
-- ============================================================================
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'onto_readonly') THEN
        CREATE ROLE onto_readonly LOGIN PASSWORD 'onto_readonly_pass';
    END IF;
END
$$;

CREATE DATABASE sample_airline OWNER onto;

\connect sample_airline;

-- Shared Reference Table (audience: b2b2b_exposed, mode: shared_reference)
CREATE TABLE ref_airports (
    airport_code VARCHAR(3) PRIMARY KEY,
    airport_name TEXT NOT NULL,
    city TEXT NOT NULL,
    country_code VARCHAR(2) NOT NULL,
    min_connection_minutes INT NOT NULL DEFAULT 45
);

-- Direct Tenant Table (audience: b2b2b_exposed, mode: direct -> airline_org_id)
-- Models Whiteboard Person -> Passenger / Employee subclasses
CREATE TABLE tbl_passenger (
    id SERIAL PRIMARY KEY,
    airline_org_id TEXT NOT NULL,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL,
    person_type TEXT NOT NULL CHECK (person_type IN ('passenger', 'employee')),
    loyalty_tier TEXT NOT NULL DEFAULT 'STANDARD',
    region TEXT NOT NULL DEFAULT 'US'
);

-- Direct Tenant Table (audience: b2b2b_exposed, mode: direct -> airline_org_id)
CREATE TABLE tbl_flight (
    id SERIAL PRIMARY KEY,
    airline_org_id TEXT NOT NULL,
    flight_number TEXT NOT NULL,
    origin_airport VARCHAR(3) NOT NULL REFERENCES ref_airports(airport_code),
    dest_airport VARCHAR(3) NOT NULL REFERENCES ref_airports(airport_code),
    departure_time TIMESTAMPTZ NOT NULL,
    arrival_time TIMESTAMPTZ NOT NULL,
    flight_status TEXT NOT NULL DEFAULT 'SCHEDULED'
);

-- Direct Tenant Table (audience: b2b2b_exposed, mode: direct -> airline_org_id)
-- Models Whiteboard Booking -> First Class Booking subclass (cabin_class = 'FIRST')
CREATE TABLE tbl_booking (
    id SERIAL PRIMARY KEY,
    airline_org_id TEXT NOT NULL,
    booking_ref TEXT NOT NULL UNIQUE,
    passenger_id INT NOT NULL REFERENCES tbl_passenger(id),
    cabin_class TEXT NOT NULL CHECK (cabin_class IN ('FIRST', 'BUSINESS', 'ECONOMY')),
    booking_status TEXT NOT NULL CHECK (booking_status IN ('CONFIRMED', 'CANCELLED', 'CHECKED_IN')),
    total_fare_usd NUMERIC(10, 2) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Inherited Tenant Table (audience: b2b2b_exposed, mode: inherited -> via tbl_booking.id)
-- Intentionally omits airline_org_id to verify inherited CTE-shadowing!
CREATE TABLE tbl_booking_segments (
    id SERIAL PRIMARY KEY,
    booking_id INT NOT NULL REFERENCES tbl_booking(id),
    flight_id INT NOT NULL REFERENCES tbl_flight(id),
    segment_order INT NOT NULL,
    seat_number TEXT NOT NULL
);

-- Internal-Only Table (audience: internal_only, mode: blocked in B2B2B!)
CREATE TABLE internal_billing (
    id SERIAL PRIMARY KEY,
    airline_org_id TEXT NOT NULL,
    billing_month DATE NOT NULL,
    platform_mrr_usd NUMERIC(12, 2) NOT NULL,
    infra_cost_usd NUMERIC(12, 2) NOT NULL,
    account_manager TEXT NOT NULL
);

-- ============================================================================
-- Seed Data: Two End-Tenants (skyline_air & nordic_wings)
-- ============================================================================
INSERT INTO ref_airports (airport_code, airport_name, city, country_code, min_connection_minutes) VALUES
    ('JFK', 'John F. Kennedy International', 'New York', 'US', 50),
    ('LHR', 'London Heathrow', 'London', 'GB', 60),
    ('FRA', 'Frankfurt Airport', 'Frankfurt', 'DE', 45),
    ('CDG', 'Charles de Gaulle', 'Paris', 'FR', 55),
    ('ORD', 'O''Hare International', 'Chicago', 'US', 45),
    ('ARN', 'Stockholm Arlanda', 'Stockholm', 'SE', 40);

INSERT INTO tbl_passenger (id, airline_org_id, full_name, email, person_type, loyalty_tier, region) VALUES
    (1, 'skyline_air', 'Elena Vance', 'elena@example.com', 'passenger', 'PLATINUM', 'US'),
    (2, 'skyline_air', 'Marcus Sterling', 'marcus@example.com', 'passenger', 'GOLD', 'EU'),
    (3, 'skyline_air', 'Devon Brooks', 'devon@skyline.internal', 'employee', 'STAFF', 'US'),
    (4, 'nordic_wings', 'Astrid Lindqvist', 'astrid@example.se', 'passenger', 'PLATINUM', 'EU'),
    (5, 'nordic_wings', 'Soren Lind', 'soren@example.se', 'passenger', 'SILVER', 'EU');

INSERT INTO tbl_flight (id, airline_org_id, flight_number, origin_airport, dest_airport, departure_time, arrival_time, flight_status) VALUES
    -- Skyline Air: Tight connection at FRA (arrives 14:15, departs 14:40 -> 25 min < 45 min = AT RISK!)
    (101, 'skyline_air', 'SK101', 'JFK', 'FRA', '2026-12-10 06:00:00+00', '2026-12-10 14:15:00+00', 'DELAYED'),
    (102, 'skyline_air', 'SK204', 'FRA', 'LHR', '2026-12-10 14:40:00+00', '2026-12-10 16:05:00+00', 'SCHEDULED'),
    -- Skyline Air: Safe connection at FRA (arrives 10:00, departs 13:00 -> 180 min)
    (103, 'skyline_air', 'SK105', 'ORD', 'FRA', '2026-12-11 01:00:00+00', '2026-12-11 10:00:00+00', 'SCHEDULED'),
    (104, 'skyline_air', 'SK210', 'FRA', 'CDG', '2026-12-11 13:00:00+00', '2026-12-11 14:15:00+00', 'SCHEDULED'),
    -- Nordic Wings: Tight connection at LHR (arrives 09:30, departs 10:05 -> 35 min < 60 min = AT RISK!)
    (201, 'nordic_wings', 'NW401', 'ARN', 'LHR', '2026-12-10 07:00:00+00', '2026-12-10 09:30:00+00', 'DELAYED'),
    (202, 'nordic_wings', 'NW502', 'LHR', 'JFK', '2026-12-10 10:05:00+00', '2026-12-10 17:45:00+00', 'SCHEDULED');

INSERT INTO tbl_booking (id, airline_org_id, booking_ref, passenger_id, cabin_class, booking_status, total_fare_usd) VALUES
    (1001, 'skyline_air', 'SKY-FC-001', 1, 'FIRST', 'CONFIRMED', 8450.00),
    (1002, 'skyline_air', 'SKY-EC-002', 2, 'ECONOMY', 'CONFIRMED', 920.00),
    (1003, 'skyline_air', 'SKY-FC-003', 3, 'FIRST', 'CONFIRMED', 7800.00),
    (2001, 'nordic_wings', 'NRD-FC-001', 4, 'FIRST', 'CONFIRMED', 9100.00),
    (2002, 'nordic_wings', 'NRD-BZ-002', 5, 'BUSINESS', 'CONFIRMED', 4200.00);

INSERT INTO tbl_booking_segments (booking_id, flight_id, segment_order, seat_number) VALUES
    -- Elena (Skyline FIRST): AT-RISK 25-min connection at FRA
    (1001, 101, 1, '1A'),
    (1001, 102, 2, '1B'),
    -- Marcus (Skyline ECONOMY): AT-RISK 25-min connection at FRA
    (1002, 101, 1, '24C'),
    (1002, 102, 2, '19A'),
    -- Devon (Skyline FIRST): SAFE 180-min connection at FRA
    (1003, 103, 1, '2A'),
    (1003, 104, 2, '2A'),
    -- Astrid (Nordic FIRST): AT-RISK 35-min connection at LHR (must NEVER leak to skyline_air!)
    (2001, 201, 1, '1A'),
    (2001, 202, 2, '1A'),
    -- Soren (Nordic BUSINESS): single leg
    (2002, 201, 1, '4D');

INSERT INTO internal_billing (airline_org_id, billing_month, platform_mrr_usd, infra_cost_usd, account_manager) VALUES
    ('skyline_air', '2026-11-01', 18500.00, 3100.00, 'Dana Park'),
    ('nordic_wings', '2026-11-01', 14200.00, 2400.00, 'Liam Chen');

-- Strictly read-only privileges for query execution role
GRANT CONNECT ON DATABASE sample_airline TO onto_readonly;
GRANT USAGE ON SCHEMA public TO onto_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO onto_readonly;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO onto_readonly;
