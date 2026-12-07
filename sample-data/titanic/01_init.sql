\set ON_ERROR_STOP on

BEGIN;

CREATE ROLE titanic_reader LOGIN PASSWORD 'titanic_readonly';
ALTER ROLE titanic_reader IN DATABASE titanic SET default_transaction_read_only = on;

CREATE SCHEMA titanic;

CREATE TABLE titanic.passenger_classes (
    class_id SMALLINT PRIMARY KEY,
    class_name TEXT NOT NULL UNIQUE
);

INSERT INTO titanic.passenger_classes (class_id, class_name)
VALUES (1, 'First'), (2, 'Second'), (3, 'Third');

CREATE TABLE titanic.embarkation_ports (
    port_code CHAR(1) PRIMARY KEY,
    port_name TEXT NOT NULL UNIQUE
);

INSERT INTO titanic.embarkation_ports (port_code, port_name)
VALUES ('C', 'Cherbourg'), ('Q', 'Queenstown'), ('S', 'Southampton');

CREATE TABLE titanic.passengers (
    passenger_id INTEGER PRIMARY KEY,
    survived BOOLEAN NOT NULL,
    class_id SMALLINT NOT NULL REFERENCES titanic.passenger_classes,
    passenger_name TEXT NOT NULL,
    sex TEXT NOT NULL,
    age_years NUMERIC(5, 2),
    siblings_spouses_aboard SMALLINT NOT NULL,
    parents_children_aboard SMALLINT NOT NULL,
    ticket_number TEXT NOT NULL,
    fare NUMERIC(10, 4),
    cabin TEXT,
    embarkation_port_code CHAR(1) REFERENCES titanic.embarkation_ports
);

\copy titanic.passengers FROM '/seed/passengers.csv' WITH (FORMAT csv, HEADER true)

COMMENT ON SCHEMA titanic IS '891 Titanic passenger records with known survival outcomes from the CC0 titanic_train dataset.';
COMMENT ON COLUMN titanic.passengers.fare IS 'Passenger fare as recorded in the source dataset.';
COMMENT ON COLUMN titanic.passengers.survived IS 'True if the passenger survived the sinking.';

GRANT CONNECT ON DATABASE titanic TO titanic_reader;
GRANT USAGE ON SCHEMA titanic TO titanic_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA titanic TO titanic_reader;

COMMIT;
