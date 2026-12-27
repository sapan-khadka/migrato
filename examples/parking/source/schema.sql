CREATE TABLE tbl_prk_person (
    prs_no BIGINT PRIMARY KEY AUTO_INCREMENT,
    nm_full VARCHAR(200) NOT NULL,
    eml_addr VARCHAR(254) NOT NULL,
    created_on DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (eml_addr)
);

CREATE TABLE tbl_prk_veh (
    veh_no BIGINT PRIMARY KEY AUTO_INCREMENT,
    prs_ref BIGINT NOT NULL,
    plate_txt VARCHAR(30) NOT NULL,
    plate_state CHAR(2) NOT NULL,
    CONSTRAINT fk_veh_person
        FOREIGN KEY (prs_ref)
        REFERENCES tbl_prk_person(prs_no),
    UNIQUE (plate_state, plate_txt)
);

CREATE TABLE tbl_prk_vio (
    vio_no BIGINT PRIMARY KEY AUTO_INCREMENT,
    veh_ref BIGINT NOT NULL,
    issued_on DATETIME NOT NULL,
    ass_amt DECIMAL(12,2) NOT NULL,
    adj_amt DECIMAL(12,2) NOT NULL DEFAULT 0,
    stat_cd SMALLINT NOT NULL,
    CONSTRAINT fk_vio_vehicle
        FOREIGN KEY (veh_ref)
        REFERENCES tbl_prk_veh(veh_no),
    CONSTRAINT chk_assessed_nonnegative
        CHECK (ass_amt >= 0),
    CONSTRAINT chk_adjustment_nonnegative
        CHECK (adj_amt >= 0),
    CONSTRAINT chk_adjustment_bounded
        CHECK (adj_amt <= ass_amt)
);

CREATE TABLE tbl_prk_pmt (
    pmt_no BIGINT PRIMARY KEY AUTO_INCREMENT,
    vio_ref BIGINT NOT NULL,
    pmt_amt DECIMAL(12,2) NOT NULL,
    paid_on DATETIME NOT NULL,
    CONSTRAINT fk_payment_violation
        FOREIGN KEY (vio_ref)
        REFERENCES tbl_prk_vio(vio_no),
    CONSTRAINT chk_payment_positive
        CHECK (pmt_amt > 0)
);

CREATE TABLE tbl_prk_permit (
    permit_no BIGINT PRIMARY KEY AUTO_INCREMENT,
    veh_ref BIGINT NOT NULL,
    permit_kind VARCHAR(30) NOT NULL,
    starts_on DATE NOT NULL,
    exp_dt DATE NOT NULL,
    CONSTRAINT fk_permit_vehicle
        FOREIGN KEY (veh_ref)
        REFERENCES tbl_prk_veh(veh_no),
    CONSTRAINT chk_permit_dates
        CHECK (exp_dt >= starts_on)
);
