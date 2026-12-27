CREATE TABLE account_holders (
    account_id UUID PRIMARY KEY,
    legacy_person_id BIGINT NOT NULL UNIQUE,
    first_name TEXT NOT NULL,
    last_name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    created_at TIMESTAMP NOT NULL
);

CREATE TABLE registered_vehicles (
    vehicle_id UUID PRIMARY KEY,
    legacy_vehicle_id BIGINT NOT NULL UNIQUE,
    account_id UUID NOT NULL
        REFERENCES account_holders(account_id),
    license_plate TEXT NOT NULL,
    registration_state CHAR(2) NOT NULL,
    UNIQUE (registration_state, license_plate)
);

CREATE TABLE citations (
    citation_id UUID PRIMARY KEY,
    legacy_violation_id BIGINT NOT NULL UNIQUE,
    vehicle_id UUID NOT NULL
        REFERENCES registered_vehicles(vehicle_id),
    issued_at TIMESTAMP NOT NULL,
    original_fine_cents BIGINT NOT NULL
        CHECK (original_fine_cents >= 0),
    adjustment_cents BIGINT NOT NULL
        CHECK (adjustment_cents >= 0),
    outstanding_balance_cents BIGINT NOT NULL
        CHECK (outstanding_balance_cents >= 0),
    citation_status TEXT NOT NULL
        CHECK (
            citation_status IN (
                'open',
                'paid',
                'void'
            )
        )
);

CREATE TABLE transactions (
    transaction_id UUID PRIMARY KEY,
    legacy_payment_id BIGINT NOT NULL UNIQUE,
    citation_id UUID NOT NULL
        REFERENCES citations(citation_id),
    amount_cents BIGINT NOT NULL
        CHECK (amount_cents > 0),
    paid_at TIMESTAMP NOT NULL
);

CREATE TABLE parking_passes (
    pass_id UUID PRIMARY KEY,
    legacy_permit_id BIGINT NOT NULL UNIQUE,
    vehicle_id UUID NOT NULL
        REFERENCES registered_vehicles(vehicle_id),
    pass_type TEXT NOT NULL,
    valid_from DATE NOT NULL,
    expires_at DATE NOT NULL,
    CONSTRAINT chk_pass_dates
        CHECK (expires_at >= valid_from)
);
