-- =====================================================================
-- 02_marts.sql : Indexes, Data Mart views, Aggregate table, Snowflake variant
-- =====================================================================

-- Indexes on fact foreign keys (created after bulk load for speed)
CREATE INDEX IF NOT EXISTS ix_fs_date     ON fact_sales(date_key);
CREATE INDEX IF NOT EXISTS ix_fs_customer ON fact_sales(customer_key);
CREATE INDEX IF NOT EXISTS ix_fs_product  ON fact_sales(product_key);
CREATE INDEX IF NOT EXISTS ix_fs_country  ON fact_sales(country_key);
CREATE INDEX IF NOT EXISTS ix_fr_date     ON fact_returns(date_key);
CREATE INDEX IF NOT EXISTS ix_fr_product  ON fact_returns(product_key);
CREATE INDEX IF NOT EXISTS ix_fr_country  ON fact_returns(country_key);

-- ---------------------------------------------------------------------
-- DATA MART 1 (View) : Sales & Marketing mart - merchandise sales,
-- denormalised to month x country x category (what the sales team reads)
-- ---------------------------------------------------------------------
DROP VIEW IF EXISTS vw_mart_sales_monthly;
CREATE VIEW vw_mart_sales_monthly AS
SELECT  d.year_num, d.quarter_num, d.year_month,
        c.region, c.market_type, c.country_name,
        p.category,
        COUNT(DISTINCT f.invoice_no)              AS orders,
        COUNT(DISTINCT f.customer_key)            AS customers,
        SUM(f.quantity)                           AS units,
        ROUND(SUM(f.line_amount_gbp), 2)          AS revenue_gbp,
        ROUND(SUM(f.line_amount_usd), 2)          AS revenue_usd
FROM    fact_sales f
JOIN    dim_date    d ON d.date_key    = f.date_key
JOIN    dim_country c ON c.country_key = f.country_key
JOIN    dim_product p ON p.product_key = f.product_key
WHERE   p.is_merchandise = 1
GROUP BY d.year_num, d.quarter_num, d.year_month, c.region, c.market_type, c.country_name, p.category;

-- ---------------------------------------------------------------------
-- DATA MART 2 (View) : Customer mart - one row per registered customer
-- (current SCD2 version) with RFM-style measures
-- ---------------------------------------------------------------------
DROP VIEW IF EXISTS vw_mart_customer;
CREATE VIEW vw_mart_customer AS
WITH s AS (
    SELECT dc.customer_id,
           MAX(d.full_date)                AS last_order_date,
           COUNT(DISTINCT f.invoice_no)    AS frequency,
           SUM(f.line_amount_gbp)          AS monetary_gbp
    FROM   fact_sales f
    JOIN   dim_customer dc ON dc.customer_key = f.customer_key
    JOIN   dim_date d      ON d.date_key      = f.date_key
    WHERE  dc.customer_key <> -1
    GROUP BY dc.customer_id
), r AS (
    SELECT dc.customer_id, SUM(fr.return_amount_gbp) AS returned_gbp
    FROM   fact_returns fr
    JOIN   dim_customer dc ON dc.customer_key = fr.customer_key
    WHERE  dc.customer_key <> -1
    GROUP BY dc.customer_id
)
SELECT  cur.customer_id, cur.country_name AS current_country, cur.cohort_month,
        cur.version_no AS scd_versions,
        s.last_order_date,
        CAST(julianday('2011-12-10') - julianday(s.last_order_date) AS INTEGER) AS recency_days,
        s.frequency,
        ROUND(s.monetary_gbp, 2)                     AS monetary_gbp,
        ROUND(COALESCE(r.returned_gbp, 0), 2)        AS returned_gbp
FROM    dim_customer cur
JOIN    s ON s.customer_id = cur.customer_id
LEFT JOIN r ON r.customer_id = cur.customer_id
WHERE   cur.is_current = 1 AND cur.customer_key <> -1;

-- ---------------------------------------------------------------------
-- AGGREGATE TABLE : month x country x category (sales + returns, drill-across)
-- ---------------------------------------------------------------------
DROP TABLE IF EXISTS agg_sales_month_country_category;
CREATE TABLE agg_sales_month_country_category AS
WITH s AS (
    SELECT d.year_month, f.country_key, p.category,
           COUNT(*) AS sales_lines, SUM(f.quantity) AS units,
           SUM(f.line_amount_gbp) AS revenue_gbp, SUM(f.line_amount_usd) AS revenue_usd
    FROM fact_sales f
    JOIN dim_date d    ON d.date_key = f.date_key
    JOIN dim_product p ON p.product_key = f.product_key
    GROUP BY d.year_month, f.country_key, p.category
), r AS (
    SELECT d.year_month, fr.country_key, p.category,
           SUM(fr.return_quantity) AS returned_units, SUM(fr.return_amount_gbp) AS returned_gbp
    FROM fact_returns fr
    JOIN dim_date d    ON d.date_key = fr.date_key
    JOIN dim_product p ON p.product_key = fr.product_key
    GROUP BY d.year_month, fr.country_key, p.category
), k AS (
    SELECT year_month, country_key, category FROM s
    UNION
    SELECT year_month, country_key, category FROM r
)
SELECT k.year_month, CAST(substr(k.year_month,1,4) AS INTEGER) AS year_num,
       k.country_key, k.category,
       COALESCE(s.sales_lines,0)     AS sales_lines,
       COALESCE(s.units,0)           AS units,
       ROUND(COALESCE(s.revenue_gbp,0),2)  AS revenue_gbp,
       ROUND(COALESCE(s.revenue_usd,0),2)  AS revenue_usd,
       COALESCE(r.returned_units,0)  AS returned_units,
       ROUND(COALESCE(r.returned_gbp,0),2) AS returned_gbp
FROM k
LEFT JOIN s ON s.year_month=k.year_month AND s.country_key=k.country_key AND s.category=k.category
LEFT JOIN r ON r.year_month=k.year_month AND r.country_key=k.country_key AND r.category=k.category;
CREATE INDEX IF NOT EXISTS ix_agg_ym ON agg_sales_month_country_category(year_month, country_key);

-- ---------------------------------------------------------------------
-- CHALLENGE : Snowflake variant of dim_country (country -> subregion -> region)
-- used only to compare Star vs Snowflake (the warehouse itself stays a Star)
-- ---------------------------------------------------------------------
DROP TABLE IF EXISTS sf_dim_region;
CREATE TABLE sf_dim_region AS
SELECT ROW_NUMBER() OVER (ORDER BY region) AS region_key, region
FROM (SELECT DISTINCT region FROM dim_country);

DROP TABLE IF EXISTS sf_dim_subregion;
CREATE TABLE sf_dim_subregion AS
SELECT ROW_NUMBER() OVER (ORDER BY c.subregion) AS subregion_key, c.subregion, r.region_key
FROM (SELECT DISTINCT subregion, region FROM dim_country) c
JOIN sf_dim_region r ON r.region = c.region;

DROP TABLE IF EXISTS sf_dim_country;
CREATE TABLE sf_dim_country AS
SELECT c.country_key, c.country_name, c.iso3, c.currency_code, c.market_type, s.subregion_key
FROM dim_country c
JOIN sf_dim_subregion s ON s.subregion = c.subregion;
