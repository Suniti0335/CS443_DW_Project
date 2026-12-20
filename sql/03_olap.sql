-- =====================================================================
-- 03_olap.sql : OLAP queries answering the business questions
-- Each query starts with:  -- @Qnn | title | OLAP operation | business question
-- Revenue = merchandise sales only (postage, fees, discounts excluded)
-- =====================================================================

-- @Q01 | Revenue roll-up Year > Quarter > Month (with subtotals) | Roll-up | BQ1
WITH base AS (
    SELECT d.year_num, d.quarter_num, d.month_num, f.line_amount_gbp AS amt, f.invoice_no
    FROM fact_sales f
    JOIN dim_date d ON d.date_key = f.date_key
    JOIN dim_product p ON p.product_key = f.product_key
    WHERE p.is_merchandise = 1
)
SELECT year_num, quarter_num, month_num, level, ROUND(revenue_gbp,0) AS revenue_gbp, orders FROM (
    SELECT year_num, quarter_num, month_num, 'Month' AS level,
           SUM(amt) AS revenue_gbp, COUNT(DISTINCT invoice_no) AS orders, 3 AS lv
    FROM base GROUP BY year_num, quarter_num, month_num
    UNION ALL
    SELECT year_num, quarter_num, NULL, 'Quarter subtotal', SUM(amt), COUNT(DISTINCT invoice_no), 2
    FROM base GROUP BY year_num, quarter_num
    UNION ALL
    SELECT year_num, NULL, NULL, 'Year subtotal', SUM(amt), COUNT(DISTINCT invoice_no), 1
    FROM base GROUP BY year_num
    UNION ALL
    SELECT NULL, NULL, NULL, 'Grand total', SUM(amt), COUNT(DISTINCT invoice_no), 0
    FROM base
)
ORDER BY COALESCE(year_num, 9999), COALESCE(quarter_num, 9), COALESCE(month_num, 99), lv;

-- @Q02 | Monthly revenue with MoM / YoY growth and running total | Window function | BQ1
WITH m AS (
    SELECT d.year_month, d.year_num, d.month_num, SUM(f.line_amount_gbp) AS revenue_gbp
    FROM fact_sales f
    JOIN dim_date d ON d.date_key = f.date_key
    JOIN dim_product p ON p.product_key = f.product_key
    WHERE p.is_merchandise = 1
    GROUP BY d.year_month, d.year_num, d.month_num
)
SELECT year_month,
       ROUND(revenue_gbp,0) AS revenue_gbp,
       ROUND(100.0*(revenue_gbp - LAG(revenue_gbp) OVER (ORDER BY year_month))
             / LAG(revenue_gbp) OVER (ORDER BY year_month), 1)               AS mom_growth_pct,
       ROUND(100.0*(revenue_gbp - LAG(revenue_gbp,12) OVER (ORDER BY year_month))
             / LAG(revenue_gbp,12) OVER (ORDER BY year_month), 1)            AS yoy_growth_pct,
       ROUND(SUM(revenue_gbp) OVER (PARTITION BY year_num ORDER BY month_num), 0) AS ytd_revenue_gbp,
       RANK() OVER (PARTITION BY year_num ORDER BY revenue_gbp DESC)          AS rank_in_year
FROM m
ORDER BY year_month;

-- @Q03 | International markets: drill-down Region > Subregion > Country (2011) | Drill-down | BQ2
SELECT c.region, c.subregion, c.country_name, c.currency_code,
       ROUND(SUM(f.line_amount_gbp),0)            AS revenue_gbp,
       ROUND(SUM(f.line_amount_usd),0)            AS revenue_usd,
       COUNT(DISTINCT f.customer_key)             AS customers,
       ROUND(100.0*SUM(f.line_amount_gbp) / SUM(SUM(f.line_amount_gbp)) OVER (), 2) AS share_of_intl_pct
FROM fact_sales f
JOIN dim_country c ON c.country_key = f.country_key
JOIN dim_date d    ON d.date_key    = f.date_key
JOIN dim_product p ON p.product_key = f.product_key
WHERE p.is_merchandise = 1 AND c.market_type = 'International' AND d.year_num = 2011
GROUP BY c.region, c.subregion, c.country_name, c.currency_code
ORDER BY revenue_gbp DESC
LIMIT 15;

-- @Q04 | Country growth 2010 vs 2011, same period Jan-Nov (pivot by year) | Pivot | BQ2
SELECT c.country_name, c.market_type,
       ROUND(SUM(CASE WHEN d.year_num=2010 THEN f.line_amount_gbp END),0) AS rev_2010_jan_nov,
       ROUND(SUM(CASE WHEN d.year_num=2011 THEN f.line_amount_gbp END),0) AS rev_2011_jan_nov,
       ROUND(100.0*(SUM(CASE WHEN d.year_num=2011 THEN f.line_amount_gbp END)
                  - SUM(CASE WHEN d.year_num=2010 THEN f.line_amount_gbp END))
                  / SUM(CASE WHEN d.year_num=2010 THEN f.line_amount_gbp END),1) AS growth_pct
FROM fact_sales f
JOIN dim_date d    ON d.date_key    = f.date_key
JOIN dim_country c ON c.country_key = f.country_key
JOIN dim_product p ON p.product_key = f.product_key
WHERE p.is_merchandise = 1 AND d.month_num BETWEEN 1 AND 11 AND d.year_num IN (2010, 2011)
GROUP BY c.country_name, c.market_type
HAVING SUM(CASE WHEN d.year_num=2010 THEN f.line_amount_gbp END) > 20000
ORDER BY rev_2011_jan_nov DESC
LIMIT 15;

-- @Q05 | Category x Year revenue matrix (pivot) | Pivot | BQ3
SELECT p.category,
       ROUND(SUM(CASE WHEN d.year_num=2010 THEN f.line_amount_gbp END),0) AS rev_2010,
       ROUND(SUM(CASE WHEN d.year_num=2011 THEN f.line_amount_gbp END),0) AS rev_2011,
       ROUND(100.0*SUM(CASE WHEN d.year_num=2011 THEN f.line_amount_gbp END)
             / (SELECT SUM(f2.line_amount_gbp) FROM fact_sales f2
                JOIN dim_date d2 ON d2.date_key=f2.date_key
                JOIN dim_product p2 ON p2.product_key=f2.product_key
                WHERE d2.year_num=2011 AND p2.is_merchandise=1),1) AS share_2011_pct,
       COUNT(DISTINCT p.product_key) AS products
FROM fact_sales f
JOIN dim_date d    ON d.date_key    = f.date_key
JOIN dim_product p ON p.product_key = f.product_key
WHERE p.is_merchandise = 1
GROUP BY p.category
ORDER BY rev_2011 DESC;

-- @Q06 | Product Pareto: top products & cumulative share (2011) | Slice + Window function | BQ3
WITH pr AS (
    SELECT p.stock_code, p.product_name, p.category, SUM(f.line_amount_gbp) AS revenue_gbp
    FROM fact_sales f
    JOIN dim_product p ON p.product_key = f.product_key
    JOIN dim_date d    ON d.date_key    = f.date_key
    WHERE p.is_merchandise = 1 AND d.year_num = 2011
    GROUP BY p.stock_code, p.product_name, p.category
), ranked AS (
    SELECT *, RANK() OVER (ORDER BY revenue_gbp DESC) AS rnk,
           100.0*SUM(revenue_gbp) OVER (ORDER BY revenue_gbp DESC ROWS UNBOUNDED PRECEDING)
                / SUM(revenue_gbp) OVER () AS cum_share_pct,
           COUNT(*) OVER () AS n_products
    FROM pr
)
SELECT rnk, stock_code, product_name, category, ROUND(revenue_gbp,0) AS revenue_gbp,
       ROUND(cum_share_pct,1) AS cum_share_pct, n_products
FROM ranked WHERE rnk <= 15 ORDER BY rnk;

-- @Q07 | Dice: Q4-2011 x EU-member markets x Christmas/Candles/Decor categories | Dice | BQ2, BQ3
SELECT c.country_name, p.category,
       ROUND(SUM(f.line_amount_gbp),0) AS revenue_gbp,
       SUM(f.quantity)                 AS units,
       COUNT(DISTINCT f.invoice_no)    AS orders
FROM fact_sales f
JOIN dim_date d    ON d.date_key    = f.date_key
JOIN dim_country c ON c.country_key = f.country_key
JOIN dim_product p ON p.product_key = f.product_key
WHERE d.year_num = 2011 AND d.quarter_num = 4
  AND c.country_name IN ('Germany','France','Ireland','Netherlands','Belgium','Spain')
  AND p.category IN ('Christmas','Candles & Lighting','Home Decor & Signs')
GROUP BY c.country_name, p.category
ORDER BY c.country_name, revenue_gbp DESC;

-- @Q08 | New vs returning customers by month + revenue share (cohort) | Drill-down + Window function | BQ4
WITH inv AS (
    SELECT d.year_month, dc.customer_id, dc.cohort_month, SUM(f.line_amount_gbp) AS amt
    FROM fact_sales f
    JOIN dim_customer dc ON dc.customer_key = f.customer_key
    JOIN dim_date d      ON d.date_key      = f.date_key
    WHERE dc.customer_key <> -1
    GROUP BY d.year_month, dc.customer_id, dc.cohort_month
)
SELECT year_month,
       SUM(CASE WHEN cohort_month = year_month THEN 1 ELSE 0 END)  AS new_customers,
       SUM(CASE WHEN cohort_month < year_month THEN 1 ELSE 0 END)  AS returning_customers,
       ROUND(100.0*SUM(CASE WHEN cohort_month < year_month THEN amt ELSE 0 END)/SUM(amt),1) AS returning_rev_share_pct
FROM inv
WHERE year_month >= '2010-01'
GROUP BY year_month
ORDER BY year_month;

-- @Q09 | Customer concentration: revenue by customer decile (NTILE) | Window function | BQ4
WITH c AS (
    SELECT customer_id, monetary_gbp FROM vw_mart_customer WHERE monetary_gbp > 0
), t AS (
    SELECT customer_id, monetary_gbp, NTILE(10) OVER (ORDER BY monetary_gbp DESC) AS decile FROM c
)
SELECT decile, COUNT(*) AS customers, ROUND(SUM(monetary_gbp),0) AS revenue_gbp,
       ROUND(100.0*SUM(monetary_gbp)/(SELECT SUM(monetary_gbp) FROM c),1) AS share_pct,
       ROUND(100.0*SUM(SUM(monetary_gbp)) OVER (ORDER BY decile)/(SELECT SUM(monetary_gbp) FROM c),1) AS cum_share_pct
FROM t GROUP BY decile ORDER BY decile;

-- @Q10 | Return (cancellation) rate by merchandise category - drill-across two facts | Drill-across (Galaxy) | BQ5
SELECT a.category,
       ROUND(SUM(a.revenue_gbp),0)  AS sales_gbp,
       ROUND(SUM(a.returned_gbp),0) AS returned_gbp,
       ROUND(100.0*SUM(a.returned_gbp)/NULLIF(SUM(a.revenue_gbp),0),2) AS return_rate_pct
FROM agg_sales_month_country_category a
WHERE a.year_num IN (2010, 2011)
  AND a.category IN (SELECT category FROM dim_product WHERE is_merchandise = 1)
GROUP BY a.category
ORDER BY return_rate_pct DESC;

-- @Q11 | Merchandise return rate by country (min £50k sales) | Slice + Drill-across | BQ5
SELECT c.country_name, c.market_type,
       ROUND(SUM(a.revenue_gbp),0)  AS sales_gbp,
       ROUND(SUM(a.returned_gbp),0) AS returned_gbp,
       ROUND(100.0*SUM(a.returned_gbp)/NULLIF(SUM(a.revenue_gbp),0),2) AS return_rate_pct
FROM agg_sales_month_country_category a
JOIN dim_country c ON c.country_key = a.country_key
WHERE a.category IN (SELECT category FROM dim_product WHERE is_merchandise = 1)
GROUP BY c.country_name, c.market_type
HAVING SUM(a.revenue_gbp) >= 50000
ORDER BY return_rate_pct DESC
LIMIT 12;

-- @Q12 | When do orders arrive? Day-of-week x day-part pivot (orders) | Pivot | BQ6
SELECT d.day_of_week, d.day_name,
       COUNT(DISTINCT CASE WHEN t.day_part='Morning'   THEN f.invoice_no END) AS morning_06_12,
       COUNT(DISTINCT CASE WHEN t.day_part='Afternoon' THEN f.invoice_no END) AS afternoon_12_17,
       COUNT(DISTINCT CASE WHEN t.day_part='Evening'   THEN f.invoice_no END) AS evening_17_22,
       COUNT(DISTINCT f.invoice_no) AS total_orders,
       ROUND(SUM(f.line_amount_gbp)/COUNT(DISTINCT f.invoice_no),1) AS avg_order_value_gbp
FROM fact_sales f
JOIN dim_date d ON d.date_key = f.date_key
JOIN dim_time t ON t.time_key = f.time_key
GROUP BY d.day_of_week, d.day_name
ORDER BY d.day_of_week;

-- @Q13 | Currency view: international revenue in GBP vs USD by quarter (FX effect) | Roll-up + Window function | BQ2
WITH q AS (
    SELECT d.year_quarter, SUM(f.line_amount_gbp) AS gbp, SUM(f.line_amount_usd) AS usd
    FROM fact_sales f
    JOIN dim_date d    ON d.date_key    = f.date_key
    JOIN dim_country c ON c.country_key = f.country_key
    JOIN dim_product p ON p.product_key = f.product_key
    WHERE c.market_type='International' AND p.is_merchandise=1
    GROUP BY d.year_quarter
)
SELECT year_quarter, ROUND(gbp,0) AS revenue_gbp, ROUND(usd,0) AS revenue_usd,
       ROUND(usd/gbp,4) AS avg_usd_per_gbp,
       ROUND(100.0*(gbp - LAG(gbp) OVER (ORDER BY year_quarter))/LAG(gbp) OVER (ORDER BY year_quarter),1) AS qoq_gbp_pct,
       ROUND(100.0*(usd - LAG(usd) OVER (ORDER BY year_quarter))/LAG(usd) OVER (ORDER BY year_quarter),1) AS qoq_usd_pct
FROM q ORDER BY year_quarter;
