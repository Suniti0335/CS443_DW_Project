-- =====================================================================
-- CS443 Final Project : Online Retail Mini Data Warehouse (SQLite)
-- 01_ddl.sql : Staging, ETL metadata, Data Quality, Dimensions, Facts
-- =====================================================================
PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------------
-- 1) STAGING AREA  (raw values kept as TEXT + lineage columns)
-- ---------------------------------------------------------------------
DROP TABLE IF EXISTS stg_retail_sales;
CREATE TABLE stg_retail_sales (
    stg_id          INTEGER PRIMARY KEY,
    invoice_raw     TEXT,
    stock_code_raw  TEXT,
    description_raw TEXT,
    quantity_raw    TEXT,
    invoice_ts_raw  TEXT,
    price_raw       TEXT,
    customer_id_raw TEXT,
    country_raw     TEXT,
    source_system   TEXT NOT NULL,      -- RETAIL_XLSX
    source_file     TEXT NOT NULL,
    source_sheet    TEXT,
    source_row      INTEGER,
    load_batch_id   INTEGER NOT NULL,
    extracted_at    TEXT NOT NULL
);

DROP TABLE IF EXISTS stg_country;
CREATE TABLE stg_country (
    stg_id          INTEGER PRIMARY KEY,
    common_name     TEXT,
    official_name   TEXT,
    cca2            TEXT,
    cca3            TEXT,
    region          TEXT,
    subregion       TEXT,
    currency_code   TEXT,
    currency_name   TEXT,
    capital         TEXT,
    area_km2        REAL,
    source_system   TEXT NOT NULL,      -- COUNTRIES_JSON
    source_file     TEXT NOT NULL,
    load_batch_id   INTEGER NOT NULL,
    extracted_at    TEXT NOT NULL
);

DROP TABLE IF EXISTS stg_fx_rate;
CREATE TABLE stg_fx_rate (
    stg_id          INTEGER PRIMARY KEY,
    rate_date_raw   TEXT,
    fx_country_raw  TEXT,
    rate_raw        TEXT,               -- local currency units per 1 USD
    source_system   TEXT NOT NULL,      -- FX_CSV
    source_file     TEXT NOT NULL,
    load_batch_id   INTEGER NOT NULL,
    extracted_at    TEXT NOT NULL
);

-- ---------------------------------------------------------------------
-- 2) ETL METADATA + DATA QUALITY
-- ---------------------------------------------------------------------
DROP TABLE IF EXISTS etl_batch_log;
CREATE TABLE etl_batch_log (
    load_batch_id   INTEGER PRIMARY KEY,
    batch_type      TEXT,               -- REFERENCE / INITIAL / INCREMENTAL
    source_desc     TEXT,
    rows_extracted  INTEGER,
    rows_loaded_sales   INTEGER,
    rows_loaded_returns INTEGER,
    rows_quarantined    INTEGER,
    rows_dropped_dup    INTEGER,
    watermark_from  TEXT,
    watermark_to    TEXT,
    started_at      TEXT,
    finished_at     TEXT
);

DROP TABLE IF EXISTS dq_log;
CREATE TABLE dq_log (
    dq_id           INTEGER PRIMARY KEY,
    load_batch_id   INTEGER,
    rule_id         TEXT,
    rule_name       TEXT,
    dq_dimension    TEXT,               -- Completeness / Validity / Uniqueness / Consistency / Accuracy / Integrity
    source_table    TEXT,
    rows_checked    INTEGER,
    rows_affected   INTEGER,
    action_taken    TEXT,               -- DROP / QUARANTINE / FIX / DEFAULT_UNKNOWN / ROUTE
    rationale       TEXT,
    logged_at       TEXT
);

DROP TABLE IF EXISTS quarantine_sales;
CREATE TABLE quarantine_sales (
    q_id            INTEGER PRIMARY KEY,
    stg_id          INTEGER,
    load_batch_id   INTEGER,
    rule_id         TEXT,
    reason          TEXT,
    invoice_raw     TEXT,
    stock_code_raw  TEXT,
    description_raw TEXT,
    quantity_raw    TEXT,
    invoice_ts_raw  TEXT,
    price_raw       TEXT,
    customer_id_raw TEXT,
    country_raw     TEXT,
    quarantined_at  TEXT
);

-- ---------------------------------------------------------------------
-- 3) DIMENSIONS  (surrogate keys; key -1 = Unknown member)
-- ---------------------------------------------------------------------
DROP TABLE IF EXISTS fact_sales;
DROP TABLE IF EXISTS fact_returns;

DROP TABLE IF EXISTS dim_date;
CREATE TABLE dim_date (
    date_key        INTEGER PRIMARY KEY,   -- YYYYMMDD, -1 = Unknown
    full_date       TEXT,
    day_of_month    INTEGER,
    day_of_week     INTEGER,               -- 1=Mon .. 7=Sun
    day_name        TEXT,
    is_weekend      INTEGER,
    week_of_year    INTEGER,
    month_num       INTEGER,
    month_name      TEXT,
    year_month      TEXT,
    quarter_num     INTEGER,
    year_quarter    TEXT,
    year_num        INTEGER,
    is_peak_season  INTEGER                -- Sep-Nov gift/Christmas build-up
);

DROP TABLE IF EXISTS dim_time;
CREATE TABLE dim_time (
    time_key        INTEGER PRIMARY KEY,   -- HHMM, -1 = Unknown
    hour_num        INTEGER,
    minute_num      INTEGER,
    hour_label      TEXT,
    day_part        TEXT                   -- Morning / Afternoon / Evening / Night
);

DROP TABLE IF EXISTS dim_country;
CREATE TABLE dim_country (
    country_key     INTEGER PRIMARY KEY,
    source_country_name TEXT UNIQUE,       -- natural key as written in retail data
    country_name    TEXT,
    iso2            TEXT,
    iso3            TEXT,
    region          TEXT,
    subregion       TEXT,
    currency_code   TEXT,
    currency_name   TEXT,
    market_type     TEXT,                  -- Domestic (UK) / International / Unknown
    is_manual_mapping INTEGER
);

DROP TABLE IF EXISTS dim_product;
CREATE TABLE dim_product (
    product_key     INTEGER PRIMARY KEY,
    stock_code      TEXT UNIQUE,           -- natural key
    product_name    TEXT,
    category        TEXT,
    product_type    TEXT,                  -- Merchandise / Postage / Fee & Charge / Discount / Manual / Gift Voucher / Sample
    is_merchandise  INTEGER,
    description_variants INTEGER,
    first_seen_date TEXT,
    last_seen_date  TEXT,
    updated_batch_id INTEGER
);

DROP TABLE IF EXISTS dim_customer;
CREATE TABLE dim_customer (
    customer_key    INTEGER PRIMARY KEY,
    customer_id     TEXT,                  -- natural key (business key)
    customer_type   TEXT,                  -- Registered / Guest-Unknown
    country_name    TEXT,                  -- SCD Type 2 tracked attribute
    first_purchase_date TEXT,              -- Type 1 attribute
    cohort_month    TEXT,                  -- Type 1 attribute
    version_no      INTEGER,
    valid_from      TEXT,
    valid_to        TEXT,
    is_current      INTEGER,
    load_batch_id   INTEGER
);
CREATE INDEX ix_dim_customer_nk ON dim_customer(customer_id, is_current);

-- Reference table (not a dimension) : daily FX, forward-filled
DROP TABLE IF EXISTS ref_fx_daily;
CREATE TABLE ref_fx_daily (
    rate_date       TEXT,
    currency_code   TEXT,
    units_per_usd   REAL,
    is_filled       INTEGER,
    PRIMARY KEY (rate_date, currency_code)
);

-- ---------------------------------------------------------------------
-- 4) FACTS  (Galaxy: two facts share conformed dimensions)
-- ---------------------------------------------------------------------
CREATE TABLE fact_sales (
    sales_key       INTEGER PRIMARY KEY,
    invoice_no      TEXT NOT NULL,         -- degenerate dimension
    invoice_line_no INTEGER NOT NULL,
    date_key        INTEGER NOT NULL REFERENCES dim_date(date_key),
    time_key        INTEGER NOT NULL REFERENCES dim_time(time_key),
    customer_key    INTEGER NOT NULL REFERENCES dim_customer(customer_key),
    product_key     INTEGER NOT NULL REFERENCES dim_product(product_key),
    country_key     INTEGER NOT NULL REFERENCES dim_country(country_key),
    quantity        INTEGER NOT NULL,
    unit_price_gbp  REAL NOT NULL,
    line_amount_gbp REAL NOT NULL,
    usd_per_gbp     REAL,
    line_amount_usd REAL,
    line_amount_local REAL,                -- in customer-country currency (NULL if no FX series)
    load_batch_id   INTEGER NOT NULL,
    UNIQUE (invoice_no, invoice_line_no)
);

CREATE TABLE fact_returns (
    return_key      INTEGER PRIMARY KEY,
    credit_note_no  TEXT NOT NULL,         -- degenerate dimension (C-invoice)
    credit_line_no  INTEGER NOT NULL,
    date_key        INTEGER NOT NULL REFERENCES dim_date(date_key),
    time_key        INTEGER NOT NULL REFERENCES dim_time(time_key),
    customer_key    INTEGER NOT NULL REFERENCES dim_customer(customer_key),
    product_key     INTEGER NOT NULL REFERENCES dim_product(product_key),
    country_key     INTEGER NOT NULL REFERENCES dim_country(country_key),
    return_quantity INTEGER NOT NULL,      -- stored positive
    unit_price_gbp  REAL NOT NULL,
    return_amount_gbp REAL NOT NULL,
    return_amount_usd REAL,
    load_batch_id   INTEGER NOT NULL,
    UNIQUE (credit_note_no, credit_line_no)
);
