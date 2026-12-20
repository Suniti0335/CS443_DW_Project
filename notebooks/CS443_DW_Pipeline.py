# %% [markdown]
# # CS443 Final Project — Online Retail Mini Data Warehouse
# **โดเมน:** ร้านค้าปลีกออนไลน์ของขวัญ/ของตกแต่ง (UK, ขายส่ง-ขายปลีก 40+ ประเทศ) ช่วง ธ.ค. 2009 – ธ.ค. 2011
#
# Notebook นี้รันได้ตั้งแต่ต้นจนจบด้วย **Run All** (สร้างฐานข้อมูลใหม่ทุกครั้ง) ครอบคลุม 10 ขั้นตอน:
# 1. Business Requirements → 2. Source Profiling → 3. Extract → Staging → 4. Transform & DQ →
# 5. Dimensional Design → 6. SCD Type 2 → 7. Load & Reconciliation → 8. Data Mart & Aggregate →
# 9. OLAP Query → 10. Dashboard & Insight
#
# ส่วนท้าทาย: **Galaxy Schema** (fact_sales + fact_returns ใช้ Dimension ร่วม), **Incremental Load** (2 batch + กันข้อมูลซ้ำข้ามชีต),
# **Star vs Snowflake**, และ **Data Mining (RFM + K-Means)**
#
# | แหล่งข้อมูล | รูปแบบ | ประเภท |
# |---|---|---|
# | UCI Online Retail II (`online_retail_II.xlsx`, 2 ชีต) | Excel | ข้อมูลจริง |
# | mledoze/countries (`countries.json`) | JSON | ข้อมูลจริง |
# | Federal Reserve H.10 via datasets/exchange-rates (`fx_daily.csv`) | CSV | ข้อมูลจริง |
# | `ref_country_mapping.csv`, `ref_product_category_rules.csv` | CSV | **กลุ่มสร้างขึ้นเอง** (ตารางอ้างอิง) |

# %%
# ---------- 0) SETUP ----------
import json, re, sqlite3, time, os, math, warnings
from pathlib import Path
from datetime import datetime
import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")
pd.set_option("display.width", 200, "display.max_columns", 30, "display.max_colwidth", 60)

BASE = Path.cwd().parent if Path.cwd().name == "notebooks" else Path.cwd()
RAW = BASE / "data" / "raw"
REF = BASE / "data" / "reference"
OUT = BASE / "data" / "processed"
CSV_OUT = OUT / "csv"
EVID = BASE / "outputs"          # profiling / DQ / reconciliation / OLAP evidence
SQL = BASE / "sql"
for p in (OUT, CSV_OUT, EVID):
    p.mkdir(parents=True, exist_ok=True)

RAW_XLSX = RAW / "online_retail_II.xlsx"
RAW_JSON = RAW / "countries.json"
RAW_FX = RAW / "fx_daily.csv"
DB_PATH = OUT / "retail_dw.db"

try:
    import python_calamine  # noqa: F401  (fast Excel reader, optional)
    XL_ENGINE = "calamine"
except ImportError:
    XL_ENGINE = "openpyxl"   # slower (~3-4 min) but always available

if DB_PATH.exists():
    DB_PATH.unlink()
con = sqlite3.connect(DB_PATH)
con.execute("PRAGMA journal_mode=OFF"); con.execute("PRAGMA synchronous=OFF")

def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def q(sql, params=()):
    return pd.read_sql_query(sql, con, params=params)

DQ_ROWS = []
def log_dq(batch, rule_id, name, dim, table, checked, affected, action, why):
    DQ_ROWS.append(dict(load_batch_id=batch, rule_id=rule_id, rule_name=name, dq_dimension=dim,
                        source_table=table, rows_checked=int(checked), rows_affected=int(affected),
                        action_taken=action, rationale=why, logged_at=now()))

print("BASE =", BASE, "| Excel engine =", XL_ENGINE, "| SQLite", sqlite3.sqlite_version)

# %% [markdown]
# ## ขั้นที่ 1 — Business Requirements
# **ผู้ใช้เป้าหมาย:** Managing Director และ Sales & Marketing Manager ของบริษัท (ตัดสินใจเรื่องสต็อกช่วงพีค, ตลาดต่างประเทศ, สินค้าหลัก, การรักษาลูกค้า และลดการยกเลิกออเดอร์)

# %%
bq = pd.DataFrame([
    ["BQ1", "ยอดขายรายเดือนเปลี่ยนแปลงอย่างไร เดือนไหนเป็นพีค และปี 2011 โตกว่า 2010 เท่าไร (YoY)",
     "Net revenue (GBP), Orders, MoM %, YoY %", "Date (Year>Quarter>Month)", "fact_sales", "Q01, Q02"],
    ["BQ2", "ตลาดต่างประเทศใด/ภูมิภาคใดสร้างรายได้สูงสุดและโตเร็วที่สุด และค่าเงินมีผลต่อรายได้เมื่อคิดเป็น USD อย่างไร",
     "Revenue GBP/USD, Growth %, Customers, Share %", "Country (Region>Subregion>Country), Date", "fact_sales", "Q03, Q04, Q07, Q13"],
    ["BQ3", "หมวดสินค้าและสินค้าใดเป็นตัวทำรายได้หลัก (Pareto 80/20)",
     "Revenue, Units, Cumulative share %", "Product (Category>Product), Date", "fact_sales", "Q05, Q06, Q07"],
    ["BQ4", "รายได้มาจากลูกค้าเก่า (กลับมาซื้อซ้ำ) เทียบลูกค้าใหม่เท่าไร และกระจุกตัวในลูกค้ารายใหญ่แค่ไหน",
     "New / Returning customers, Returning revenue share %, Decile share %", "Customer (cohort), Date", "fact_sales", "Q08, Q09"],
    ["BQ5", "หมวดสินค้า/ประเทศใดมีอัตราการยกเลิก-คืนสินค้า (มูลค่า) สูงที่สุด",
     "Returned GBP, Return rate %", "Product, Country, Date", "fact_returns + fact_sales", "Q10, Q11"],
    ["BQ6", "ลูกค้าสั่งซื้อวันไหน/ช่วงเวลาใดมากที่สุด (ใช้วางแผนกำลังคนและเวลาส่งแคมเปญ)",
     "Orders, Avg order value", "Date (Day of week), Time (Day part/Hour)", "fact_sales", "Q12"],
], columns=["id", "business_question", "measures", "dimensions", "fact", "olap_queries"])

bus_matrix = pd.DataFrame(
    [["Sales (invoice line)", "✓", "✓", "✓", "✓", "✓"],
     ["Returns / Cancellations (credit-note line)", "✓", "✓", "✓", "✓", "✓"]],
    columns=["Business process / Fact", "dim_date", "dim_time", "dim_customer", "dim_product", "dim_country"])
bq.to_csv(EVID / "step1_business_questions.csv", index=False, encoding="utf-8-sig")
bus_matrix.to_csv(EVID / "step1_bus_matrix.csv", index=False, encoding="utf-8-sig")
display(bq); display(bus_matrix)

# %% [markdown]
# ## ขั้นที่ 2 — Source Profiling
# อ่านไฟล์ต้นฉบับ (ไม่แก้ไข) เพื่อสำรวจจำนวนแถว ชนิดข้อมูล ค่าว่าง ค่าซ้ำ และรูปแบบที่ไม่สม่ำเสมอ

# %%
t0 = time.time()
xl_sheets = pd.read_excel(RAW_XLSX, sheet_name=None, engine=XL_ENGINE)
raw_retail = pd.concat([d.assign(_sheet=s) for s, d in xl_sheets.items()], ignore_index=True)
raw_json = json.loads(RAW_JSON.read_text(encoding="utf-8"))
raw_fx = pd.read_csv(RAW_FX, dtype=str, keep_default_na=False)
print(f"read raw in {time.time()-t0:.1f}s | sheets: {list(xl_sheets)}")

def profile(df, name, fmt):
    rows = []
    for c in df.columns:
        s = df[c]
        rows.append(dict(source=name, format=fmt, column=c, dtype=str(s.dtype),
                         non_null=int(s.notna().sum()),
                         nulls=int(s.isna().sum() + (s.astype(str).str.strip() == "").sum()),
                         distinct=int(s.nunique(dropna=True)),
                         example=str(s.dropna().iloc[0])[:40] if s.notna().any() else ""))
    return pd.DataFrame(rows)

json_flat = pd.DataFrame([{"name.common": d["name"]["common"], "cca2": d.get("cca2"), "cca3": d.get("cca3"),
                           "region": d.get("region"), "subregion": d.get("subregion") or None,
                           "currencies": ",".join(d.get("currencies") or {}) or None,
                           "capital": ",".join(d.get("capital") or []) or None, "area": d.get("area")} for d in raw_json])
col_profile = pd.concat([
    profile(raw_retail.drop(columns="_sheet"), "online_retail_II.xlsx", "Excel"),
    profile(json_flat, "countries.json", "JSON"),
    profile(raw_fx.replace("", np.nan), "fx_daily.csv", "CSV")], ignore_index=True)

inventory = pd.DataFrame([
    dict(source="S1 Online Retail II", file="online_retail_II.xlsx", format="Excel (2 sheets)",
         rows=len(raw_retail), columns=8, period=f"{raw_retail.InvoiceDate.min():%Y-%m-%d} to {raw_retail.InvoiceDate.max():%Y-%m-%d}",
         exact_duplicate_rows=int(raw_retail.drop(columns="_sheet").duplicated().sum()), join_key="Country, InvoiceDate, StockCode, Customer ID"),
    dict(source="S2 World countries (mledoze)", file="countries.json", format="JSON (nested)",
         rows=len(raw_json), columns=len(raw_json[0]), period="current snapshot",
         exact_duplicate_rows=int(json_flat.duplicated().sum()), join_key="name.common -> Country; currencies -> FX"),
    dict(source="S3 FRB H.10 exchange rates", file="fx_daily.csv", format="CSV",
         rows=len(raw_fx), columns=3, period=f"{raw_fx.Date.min()} to {raw_fx.Date.max()}",
         exact_duplicate_rows=int(raw_fx.duplicated().sum()), join_key="Date + currency (via country)"),
])

r = raw_retail
inv = r["Invoice"].astype(str)
overlap_inv = set(xl_sheets[list(xl_sheets)[0]]["Invoice"].astype(str)) & set(xl_sheets[list(xl_sheets)[1]]["Invoice"].astype(str))
json_names = {d["name"]["common"] for d in raw_json}
fx_win = raw_fx[(raw_fx.Date >= "2009-12-01") & (raw_fx.Date <= "2011-12-09")]
issues = pd.DataFrame([
    ["S1", "Invoice", "Uniqueness", "ใบแจ้งหนี้ช่วง 1–9 ธ.ค. 2010 ซ้ำกันทั้ง 2 ชีต", len(overlap_inv), "invoices"],
    ["S1", "ทุกคอลัมน์", "Uniqueness", "แถวซ้ำทุกคอลัมน์ (exact duplicate)", int(r.drop(columns="_sheet").duplicated().sum()), "rows"],
    ["S1", "Customer ID", "Completeness", "ไม่มีรหัสลูกค้า (guest)", int(r["Customer ID"].isna().sum()), "rows"],
    ["S1", "Customer ID", "Consistency", "เก็บเป็นทศนิยม เช่น 13085.0 แทนรหัสข้อความ", int(r["Customer ID"].notna().sum()), "rows"],
    ["S1", "Description", "Completeness", "ไม่มีชื่อสินค้า", int(r.Description.isna().sum()), "rows"],
    ["S1", "Description", "Consistency", "มีช่องว่างหัว/ท้าย หรือเว้นวรรคซ้อน", int((r.Description.dropna() != r.Description.dropna().str.strip().str.replace(r"\s+", " ", regex=True)).sum()), "rows"],
    ["S1", "StockCode/Description", "Consistency", "รหัสสินค้าเดียวมีหลายชื่อ", int((r.groupby("StockCode").Description.nunique() > 1).sum()), "stock codes"],
    ["S1", "Price", "Validity", "ราคา ≤ 0 (ของแถม/ปรับยอด/หนี้สูญ)", int((r.Price <= 0).sum()), "rows"],
    ["S1", "Quantity", "Consistency", "จำนวนติดลบแต่ไม่ใช่ใบยกเลิก (C)", int(((r.Quantity < 0) & ~inv.str.startswith("C")).sum()), "rows"],
    ["S1", "Invoice", "Integrity", "ใบยกเลิก/คืนสินค้า (ขึ้นต้น C) ปนกับยอดขาย", int(inv.str.startswith("C").sum()), "rows"],
    ["S1", "StockCode", "Validity", "รหัสที่ไม่ใช่สินค้า (POST, DOT, M, BANK CHARGES, TEST…) ", int((~r.StockCode.astype(str).str.match(r"^\d{5}") & ~r.StockCode.astype(str).str.upper().str.startswith("DCGS")).sum()), "rows"],
    ["S1", "Quantity", "Accuracy", "ออเดอร์ผิดปกติ ≥10,000 ชิ้น (ยกเลิกทันที)", int((r.Quantity.abs() >= 10000).sum()), "rows"],
    ["S1", "Country", "Consistency", "ชื่อประเทศไม่ตรงมาตรฐาน (EIRE, RSA, USA, Unspecified …)", int((~r.Country.isin(json_names)).sum()), "rows"],
    ["S2", "currencies", "Accuracy", "สกุลเงินเป็นค่าปัจจุบัน (เช่น Lithuania = EUR แต่ปี 2011 ใช้ LTL)", 1, "countries"],
    ["S2", "name.common", "Consistency", "ชื่อประเทศสมัยใหม่ต่างจากข้อมูลขาย (Czechia vs Czech Republic)", int(len(set(r.Country) - json_names)), "names"],
    ["S3", "Exchange rate", "Completeness", "ไม่มีอัตราแลกเปลี่ยนวันหยุด/ค่าว่างในช่วงที่ใช้", int((fx_win["Exchange rate"] == "").sum()), "rows (in window)"],
    ["S3", "Country", "Consistency", "ใช้ชื่อประเทศ/‘Euro’ แทนรหัสสกุลเงิน ISO", int(raw_fx.Country.nunique()), "labels"],
], columns=["source", "column", "dq_dimension", "issue_found", "count", "unit"])

inventory.to_csv(EVID / "step2_source_inventory.csv", index=False, encoding="utf-8-sig")
col_profile.to_csv(EVID / "step2_column_profile.csv", index=False, encoding="utf-8-sig")
issues.to_csv(EVID / "step2_dq_issues.csv", index=False, encoding="utf-8-sig")
display(inventory); display(col_profile); display(issues)

# %% [markdown]
# ## ขั้นที่ 3 — Extract → Staging
# สร้างตารางด้วย DDL (`sql/01_ddl.sql`) แล้วดึงทุกแหล่งเข้า `stg_*` ในโครงสร้างกลาง (เก็บค่าดิบเป็น TEXT) พร้อมคอลัมน์ lineage:
# `source_system`, `source_file`, `source_sheet`, `source_row`, `load_batch_id`, `extracted_at`
#
# * **Batch 0 (REFERENCE):** countries.json + fx_daily.csv
# * **Batch 1 (INITIAL):** ชีต *Year 2009-2010*
# * **Batch 2 (INCREMENTAL):** ชีต *Year 2010-2011* (โหลดเพิ่มเฉพาะข้อมูลใหม่)

# %%
con.executescript((SQL / "01_ddl.sql").read_text(encoding="utf-8"))

def batch_log(batch_id, **kw):
    cols = ", ".join(kw); ph = ", ".join("?" * len(kw))
    con.execute(f"INSERT OR REPLACE INTO etl_batch_log (load_batch_id, {cols}) VALUES (?, {ph})", (batch_id, *kw.values()))

# --- Batch 0 : reference sources -------------------------------------------------
started = now()
stg_country = pd.DataFrame([{
    "common_name": d["name"]["common"], "official_name": d["name"]["official"],
    "cca2": d.get("cca2"), "cca3": d.get("cca3"), "region": d.get("region"), "subregion": d.get("subregion") or None,
    "currency_code": next(iter(d.get("currencies") or {}), None),
    "currency_name": (next(iter((d.get("currencies") or {}).values()), {}) or {}).get("name"),
    "capital": ", ".join(d.get("capital") or []), "area_km2": d.get("area")} for d in raw_json])
stg_country = stg_country.assign(source_system="COUNTRIES_JSON", source_file=RAW_JSON.name, load_batch_id=0, extracted_at=now())
stg_country.to_sql("stg_country", con, if_exists="append", index=False)

stg_fx = raw_fx.rename(columns={"Date": "rate_date_raw", "Country": "fx_country_raw", "Exchange rate": "rate_raw"})
stg_fx = stg_fx.assign(source_system="FX_CSV", source_file=RAW_FX.name, load_batch_id=0, extracted_at=now())
stg_fx.to_sql("stg_fx_rate", con, if_exists="append", index=False)
batch_log(0, batch_type="REFERENCE", source_desc="countries.json + fx_daily.csv",
          rows_extracted=len(stg_country) + len(stg_fx), started_at=started, finished_at=now())

def extract_retail(batch_id, sheet):
    """Extract one Excel sheet to stg_retail_sales, values as raw text + lineage."""
    df = xl_sheets[sheet]                       # already read from the xlsx file above
    def txt(s):
        return s.astype(object).where(s.notna(), None).map(lambda v: None if v is None else str(v))
    stg = pd.DataFrame({
        "invoice_raw": txt(df["Invoice"]), "stock_code_raw": txt(df["StockCode"]),
        "description_raw": txt(df["Description"]), "quantity_raw": txt(df["Quantity"]),
        "invoice_ts_raw": df["InvoiceDate"].dt.strftime("%Y-%m-%d %H:%M:%S"),
        "price_raw": txt(df["Price"]), "customer_id_raw": txt(df["Customer ID"]),
        "country_raw": txt(df["Country"])})
    stg = stg.assign(source_system="RETAIL_XLSX", source_file=RAW_XLSX.name, source_sheet=sheet,
                     source_row=np.arange(len(df)) + 2, load_batch_id=batch_id, extracted_at=now())
    stg.to_sql("stg_retail_sales", con, if_exists="append", index=False, chunksize=50000)
    return len(stg)

display(q("SELECT source_system, COUNT(*) rows_staged FROM stg_country GROUP BY 1 UNION ALL SELECT source_system, COUNT(*) FROM stg_fx_rate GROUP BY 1"))

# %% [markdown]
# ## ขั้นที่ 5 (ส่วนที่ 1) — Conformed Dimensions จากข้อมูลอ้างอิง
# `dim_date`, `dim_time`, `dim_country` (JSON + ตาราง mapping ที่กลุ่มสร้าง) และ `ref_fx_daily` (CSV)
# ทุก Dimension มี **Surrogate Key** และแถว **Unknown (key = -1)**

# %%
# ---- dim_date (SCD Type 0: calendar facts never change) ----
dates = pd.date_range("2009-12-01", "2011-12-31", freq="D")
dim_date = pd.DataFrame({
    "date_key": dates.strftime("%Y%m%d").astype(int), "full_date": dates.strftime("%Y-%m-%d"),
    "day_of_month": dates.day, "day_of_week": dates.dayofweek + 1, "day_name": dates.day_name(),
    "is_weekend": (dates.dayofweek >= 5).astype(int), "week_of_year": dates.isocalendar().week.values.astype(int),
    "month_num": dates.month, "month_name": dates.month_name(), "year_month": dates.strftime("%Y-%m"),
    "quarter_num": dates.quarter, "year_quarter": [f"{y}-Q{qq}" for y, qq in zip(dates.year, dates.quarter)],
    "year_num": dates.year, "is_peak_season": dates.month.isin([9, 10, 11]).astype(int)})
unknown_date = pd.DataFrame([dict(date_key=-1, full_date=None, day_of_month=None, day_of_week=None, day_name="Unknown",
                                  is_weekend=None, week_of_year=None, month_num=None, month_name="Unknown", year_month="Unknown",
                                  quarter_num=None, year_quarter="Unknown", year_num=None, is_peak_season=None)])
pd.concat([unknown_date, dim_date]).to_sql("dim_date", con, if_exists="append", index=False)

# ---- dim_time (minute grain, SCD Type 0) ----
hh, mm = np.divmod(np.arange(1440), 60)
part = np.select([hh < 6, hh < 12, hh < 17, hh < 22], ["Night", "Morning", "Afternoon", "Evening"], "Night")
dim_time = pd.DataFrame({"time_key": hh * 100 + mm, "hour_num": hh, "minute_num": mm,
                         "hour_label": [f"{h:02d}:00" for h in hh], "day_part": part})
pd.concat([pd.DataFrame([dict(time_key=-1, hour_num=None, minute_num=None, hour_label="Unknown", day_part="Unknown")]), dim_time]) \
  .to_sql("dim_time", con, if_exists="append", index=False)

# ---- dim_country : integrate retail country names + JSON + group-made mapping ----
ref_map = pd.read_csv(REF / "ref_country_mapping.csv", dtype=str, keep_default_na=False).replace("", None)
sc = q("SELECT * FROM stg_country")
retail_countries = sorted(raw_retail["Country"].dropna().astype(str).str.strip().unique())
rows = []
def mv(m, col):
    """mapping value or None (handles NaN)"""
    if m is None: return None
    v = m[col]
    return None if pd.isna(v) or v == "" else v
for name in retail_countries:
    m = ref_map[ref_map.source_country_name == name]
    m = m.iloc[0] if len(m) else None
    if m is not None and mv(m, "json_common_name") is None and mv(m, "override_country_name") is None:
        continue                                   # 'Unspecified' -> Unknown member (key -1)
    json_name = mv(m, "json_common_name") or (None if mv(m, "override_country_name") else name)
    j = sc[sc.common_name == json_name]
    j = j.iloc[0] if len(j) else None
    rows.append(dict(
        source_country_name=name,
        country_name=mv(m, "override_country_name") or j.common_name,
        iso2=None if j is None else j.cca2, iso3=None if j is None else j.cca3,
        region=mv(m, "override_region") or j.region,
        subregion=mv(m, "override_subregion") or j.subregion,
        currency_code=mv(m, "override_currency_code") or j.currency_code,
        currency_name=None if j is None else j.currency_name,
        is_manual_mapping=int(m is not None)))
dim_country = pd.DataFrame(rows)
dim_country.loc[dim_country.currency_code == "LTL", "currency_name"] = "Lithuanian litas"
dim_country.loc[dim_country.currency_code == "XCD", "currency_name"] = "Eastern Caribbean dollar"
dim_country.loc[dim_country.currency_code == "GBP", "currency_name"] = "British pound"
dim_country.loc[dim_country.currency_code == "EUR", "currency_name"] = "Euro"
dim_country["market_type"] = np.where(dim_country.country_name == "United Kingdom", "Domestic", "International")
dim_country = dim_country.sort_values("country_name").reset_index(drop=True)
dim_country.insert(0, "country_key", np.arange(1, len(dim_country) + 1))
unknown_country = pd.DataFrame([dict(country_key=-1, source_country_name="Unspecified", country_name="Unknown", iso2=None, iso3=None,
                                     region="Unknown", subregion="Unknown", currency_code=None, currency_name=None,
                                     market_type="Unknown", is_manual_mapping=1)])
dim_country = pd.concat([unknown_country, dim_country], ignore_index=True)
dim_country.to_sql("dim_country", con, if_exists="append", index=False)

n_alias = int(raw_retail.Country.isin(ref_map.source_country_name).sum())
log_dq(0, "R11", "Standardise country names (EIRE, RSA, USA, Korea, Czech Republic, …) via mapping table", "Consistency",
       "stg_retail_sales.country_raw", len(raw_retail), n_alias, "FIX",
       "ชื่อประเทศต้องตรงกับ JSON เพื่อเชื่อม region/สกุลเงิน; 'Unspecified' ใช้สมาชิก Unknown (-1) แทนการทิ้งยอดขาย")
log_dq(0, "R13", "Correct current-state currency to historical currency (Lithuania EUR -> LTL)", "Accuracy",
       "stg_country.currency_code", len(dim_country), 1, "FIX",
       "JSON เป็นข้อมูลปัจจุบัน แต่ช่วง 2009-2011 ลิทัวเนียยังใช้ LTL หากไม่แก้จะคำนวณรายได้สกุลท้องถิ่นผิด")

# ---- ref_fx_daily : FX CSV -> currency code via JSON, forward-fill holidays ----
fx = q("SELECT rate_date_raw, fx_country_raw, rate_raw FROM stg_fx_rate")
fx_ccy = {c: (sc.loc[sc.common_name == c, "currency_code"].iloc[0] if (sc.common_name == c).any() else None)
          for c in fx.fx_country_raw.unique()}
fx_ccy["Euro"] = "EUR"
fx["currency_code"] = fx.fx_country_raw.map(fx_ccy)
fx["rate_date"] = pd.to_datetime(fx.rate_date_raw)
fx["units_per_usd"] = pd.to_numeric(fx.rate_raw, errors="coerce")
fx = fx[(fx.rate_date >= "2009-11-01") & (fx.rate_date <= "2011-12-31") & fx.currency_code.notna()]
cal = pd.date_range("2009-11-01", "2011-12-31", freq="D", name="rate_date")
grid = fx.pivot_table(index="rate_date", columns="currency_code", values="units_per_usd").reindex(cal)
grid = grid.loc[:, grid.notna().any()]                       # currencies with data in the window
missing_before = int(grid.loc["2009-12-01":].isna().sum().sum())
ref_fx = grid.stack(future_stack=True).rename("raw").reset_index()
ref_fx["units_per_usd"] = grid.ffill().stack(future_stack=True).values
ref_fx["is_filled"] = (ref_fx.raw.isna() & ref_fx.units_per_usd.notna()).astype(int)
ref_fx = ref_fx.dropna(subset=["units_per_usd"]).drop(columns="raw")
usd = pd.DataFrame({"rate_date": cal, "currency_code": "USD", "units_per_usd": 1.0, "is_filled": 0})
ref_fx = pd.concat([ref_fx, usd], ignore_index=True)
ref_fx["rate_date"] = ref_fx.rate_date.dt.strftime("%Y-%m-%d")
ref_fx = ref_fx[ref_fx.rate_date >= "2009-12-01"]
ref_fx.to_sql("ref_fx_daily", con, if_exists="append", index=False)
log_dq(0, "R12", "Fill missing FX rates on weekends/US holidays (forward-fill last business day)", "Completeness",
       "stg_fx_rate.rate_raw", grid.size, missing_before, "FIX",
       "ยอดขายเกิดวันเสาร์-อาทิตย์/วันหยุดสหรัฐฯ ที่ไม่มีอัตรา จึงใช้อัตราวันทำการล่าสุด (แนวปฏิบัติทางบัญชี) แทนการทิ้งแถว")

display(q("SELECT * FROM dim_country ORDER BY country_key LIMIT 12"))
display(q("SELECT currency_code, COUNT(*) days, SUM(is_filled) filled_days, ROUND(AVG(units_per_usd),4) avg_units_per_usd FROM ref_fx_daily GROUP BY 1"))

# %% [markdown]
# ## ขั้นที่ 4 — Transform & Data Quality (ฟังก์ชันที่ใช้ซ้ำทุก batch)
# กฎทำความสะอาด (รวม 13 กฎ ครอบคลุม 6 มิติ: Uniqueness, Validity, Consistency, Accuracy, Completeness, Integrity)
#
# | กฎ | มิติ | การจัดการ |
# |---|---|---|
# | R01 ใบแจ้งหนี้ที่โหลดแล้วใน batch ก่อน (ซ้ำข้ามชีต) | Uniqueness | DROP (incremental watermark) |
# | R02 แถวซ้ำทุกคอลัมน์ | Uniqueness | DROP (เก็บแถวแรก) |
# | R03 รหัสทดสอบ/ปรับยอด/หนี้สูญ (TEST, ADJUST, B) | Validity | QUARANTINE |
# | R04 ราคาต่อหน่วย ≤ 0 | Validity | QUARANTINE |
# | R05 เครื่องหมายจำนวนขัดกับประเภทเอกสาร | Consistency | QUARANTINE |
# | R06 ออเดอร์ผิดพลาดจำนวนมหาศาลที่ถูกยกเลิกทันที | Accuracy | QUARANTINE ทั้งคู่ |
# | R07 ใบยกเลิก (C…) | Integrity | ROUTE → fact_returns |
# | R08 ไม่มีชื่อสินค้า | Completeness | FIX (เติมจาก product master) |
# | R09 ไม่มีรหัสลูกค้า | Completeness | DEFAULT_UNKNOWN (key -1) |
# | R10 รูปแบบข้อความ (ช่องว่าง/ตัวพิมพ์) | Consistency | FIX |
# | R11–R13 ประเทศ/FX/สกุลเงิน | Consistency/Completeness/Accuracy | FIX (ทำไปแล้วด้านบน) |

# %%
cat_rules = pd.read_csv(REF / "ref_product_category_rules.csv").sort_values("priority")
cat_rules["rx"] = cat_rules.regex_pattern.map(lambda p: re.compile(p))
NON_MERCH = {"POST": "Postage", "DOT": "Postage", "C2": "Postage", "M": "Manual", "BANK CHARGES": "Fee & Charge",
             "AMAZONFEE": "Fee & Charge", "CRUK": "Fee & Charge", "D": "Discount", "S": "Sample"}

def classify(code, name):
    if code in NON_MERCH: return NON_MERCH[code], 0, NON_MERCH[code]
    if code.startswith("GIFT_"): return "Gift Voucher", 0, "Gift Voucher"
    for _, rr in cat_rules.iterrows():
        if name and rr.rx.search(name): return "Merchandise", 1, rr.category
    return "Merchandise", 1, "Other Merchandise"

country_lookup = dim_country.set_index("source_country_name")
desc_counts = pd.DataFrame(columns=["stock_code", "description", "n"])    # running product-name statistics
loaded_invoices = set()                                                    # incremental watermark (natural key)
QUAR_FRAMES = []

def transform_batch(batch_id):
    s = q("SELECT * FROM stg_retail_sales WHERE load_batch_id = ?", (batch_id,))
    n0 = len(s)
    s["status"], s["rule_id"] = "OK", None
    # --- parse + R10 formatting (Consistency) ---
    s["invoice_no"] = s.invoice_raw.str.strip()
    s["stock_code"] = s.stock_code_raw.str.strip().str.upper()
    s["desc_clean"] = s.description_raw.str.strip().str.upper().str.replace(r"\s+", " ", regex=True)
    fixed_fmt = int(((s.desc_clean != s.description_raw) & s.description_raw.notna()).sum() + (s.stock_code != s.stock_code_raw).sum())
    s["quantity"] = pd.to_numeric(s.quantity_raw).astype(int)
    s["unit_price"] = pd.to_numeric(s.price_raw)
    s["ts"] = pd.to_datetime(s.invoice_ts_raw)
    s["customer_id"] = s.customer_id_raw.map(lambda v: None if pd.isna(v) else str(int(float(v)))).astype(object)
    s["is_credit"] = s.invoice_no.str.startswith("C")
    log_dq(batch_id, "R10", "Trim / upper-case / collapse spaces in Description & StockCode", "Consistency",
           "stg_retail_sales", n0, fixed_fmt, "FIX", "ชื่อเดียวกันที่ต่างแค่ช่องว่างหรือตัวพิมพ์จะถูกนับเป็นสินค้าคนละตัว")

    def mark(mask, status, rule):
        m = mask & (s.status == "OK")
        s.loc[m, "status"] = status; s.loc[m, "rule_id"] = rule
        return int(m.sum())

    # R01 Uniqueness – invoice already loaded by an earlier batch (sheet overlap 1–9 Dec 2010)
    n = mark(s.invoice_no.isin(loaded_invoices), "DROP", "R01")
    log_dq(batch_id, "R01", "Invoice already loaded in previous batch (cross-sheet overlap)", "Uniqueness", "stg_retail_sales", n0, n,
           "DROP", "ทั้ง 2 ชีตมีใบแจ้งหนี้ 1–9 ธ.ค. 2010 ชุดเดียวกัน ถ้าไม่ตัดออกยอดขายช่วงนั้นจะนับซ้ำ 2 เท่า")
    # R02 Uniqueness – exact duplicate lines
    key = ["invoice_no", "stock_code", "desc_clean", "quantity", "ts", "unit_price", "customer_id", "country_raw"]
    n = mark(s[key].astype(str).duplicated(keep="first"), "DROP", "R02")
    log_dq(batch_id, "R02", "Exact duplicate invoice line (all columns identical)", "Uniqueness", "stg_retail_sales", n0, n,
           "DROP", "แถวที่เหมือนกันทุกค่าในใบเดียวกันเป็นการบันทึกซ้ำของระบบ เก็บไว้แถวแรก")
    # R03 Validity – test / adjustment / bad-debt codes
    n = mark(s.stock_code.str.match(r"^(TEST\d*|ADJUST\d*|B)$"), "QUAR", "R03")
    log_dq(batch_id, "R03", "Test, manual adjustment or bad-debt codes (TEST*, ADJUST*, B)", "Validity", "stg_retail_sales", n0, n,
           "QUARANTINE", "ไม่ใช่การขายจริง (ทดสอบระบบ/ตัดหนี้สูญ) กักไว้ให้ฝ่ายบัญชีตรวจ ไม่ให้ปนรายได้")
    # R04 Validity – non-positive price
    n = mark(s.unit_price <= 0, "QUAR", "R04")
    log_dq(batch_id, "R04", "Unit price <= 0", "Validity", "stg_retail_sales", n0, n, "QUARANTINE",
           "ราคาศูนย์/ติดลบเป็นของแถม ปรับสต็อก หรือคีย์ผิด ไม่มีรายได้จริง จึงกักไว้แทนการลบเพื่อให้ตรวจย้อนได้")
    # R05 Consistency – quantity sign contradicts document type
    n = mark(((s.quantity < 0) & ~s.is_credit) | ((s.quantity > 0) & s.is_credit), "QUAR", "R05")
    log_dq(batch_id, "R05", "Quantity sign inconsistent with document type", "Consistency", "stg_retail_sales", n0, n,
           "QUARANTINE", "ใบขายต้องมีจำนวนบวก ใบยกเลิกต้องติดลบ ถ้าขัดกันไม่รู้ว่าเป็นขายหรือคืน")
    # R06 Accuracy – huge erroneous orders that were reversed immediately
    big = s[(s.status == "OK") & (s.quantity.abs() >= 10000)]
    pos, neg = big[big.quantity > 0], big[big.quantity < 0]
    pair = pos.merge(neg, on=["stock_code", "customer_id"], suffixes=("_s", "_c"))
    pair = pair[pair.quantity_s == -pair.quantity_c]
    n = mark(s.stg_id.isin(set(pair.stg_id_s) | set(pair.stg_id_c)), "QUAR", "R06")
    log_dq(batch_id, "R06", "Bulk order >= 10,000 units with an exact reversing credit note", "Accuracy", "stg_retail_sales", n0, n,
           "QUARANTINE", "เช่น 80,995 ชิ้นแล้วยกเลิกทั้งหมดในไม่กี่นาที ถ้าโหลดจะทำให้ยอดขายรายวัน/สินค้าเพี้ยนรุนแรง")
    # R07 Integrity – credit notes routed to the returns fact
    n = mark(s.is_credit, "RETURN", "R07")
    log_dq(batch_id, "R07", "Credit note lines (Invoice starts with 'C') routed to fact_returns", "Integrity", "stg_retail_sales", n0, n,
           "ROUTE", "การยกเลิกเป็นกระบวนการธุรกิจคนละแบบกับการขาย แยกเป็น fact_returns (Galaxy) ไม่หักปนในยอดขาย")
    return s

def update_product_dim(s, batch_id):
    """SCD Type 1 product dimension: name = most frequent clean description so far (overwrite)."""
    global desc_counts
    ok = s[s.status.isin(["OK", "RETURN"])]
    new_counts = ok.dropna(subset=["desc_clean"]).groupby(["stock_code", "desc_clean"]).size().rename("n").reset_index() \
                   .rename(columns={"desc_clean": "description"})
    desc_counts = pd.concat([desc_counts, new_counts]).groupby(["stock_code", "description"], as_index=False)["n"].sum()
    best = desc_counts.sort_values(["stock_code", "n", "description"], ascending=[True, False, True]).drop_duplicates("stock_code")
    variants = desc_counts.groupby("stock_code").size().rename("description_variants")
    seen = ok.groupby("stock_code").ts.agg(["min", "max"])
    old = q("SELECT * FROM dim_product WHERE product_key <> -1")
    codes = sorted(set(ok.stock_code) | set(old.stock_code))
    prod = pd.DataFrame({"stock_code": codes}).merge(best[["stock_code", "description"]], how="left").merge(
        variants.reset_index(), how="left")
    prod = prod.merge(old[["stock_code", "product_key", "product_name", "first_seen_date", "last_seen_date"]], how="left")
    prod["product_name_new"] = prod.description.fillna(prod.product_name).fillna("UNKNOWN PRODUCT")
    changed = int((prod.product_name.notna() & (prod.product_name != prod.product_name_new)).sum())
    prod["first_seen_date"] = prod.first_seen_date.fillna(prod.stock_code.map(seen["min"]).dt.strftime("%Y-%m-%d"))
    last_new = prod.stock_code.map(seen["max"]).dt.strftime("%Y-%m-%d")
    a, b = prod.last_seen_date.fillna(""), last_new.fillna("")
    prod["last_seen_date"] = np.where(b > a, b, a)
    cls = [classify(c, nm) for c, nm in zip(prod.stock_code, prod.product_name_new)]
    prod["product_type"], prod["is_merchandise"], prod["category"] = zip(*cls)
    start = int(old.product_key.max()) + 1 if len(old) else 1
    newm = prod.product_key.isna()
    prod.loc[newm, "product_key"] = np.arange(start, start + newm.sum())
    prod["product_key"] = prod.product_key.astype(int)
    prod["description_variants"] = prod.description_variants.fillna(0).astype(int)
    prod["updated_batch_id"] = batch_id
    out = prod[["product_key", "stock_code", "product_name_new", "category", "product_type", "is_merchandise",
                "description_variants", "first_seen_date", "last_seen_date", "updated_batch_id"]].rename(columns={"product_name_new": "product_name"})
    # SCD Type 1 = overwrite existing rows in place (UPDATE), insert new products
    upd_cols = [c for c in out.columns if c not in ("product_key", "stock_code")]
    existing = out[~newm.values]
    con.executemany(f"UPDATE dim_product SET {', '.join(c + ' = ?' for c in upd_cols)} WHERE product_key = ?",
                    [tuple(None if pd.isna(v) else (v.item() if hasattr(v, "item") else v) for v in r) + (int(k),)
                     for r, k in zip(existing[upd_cols].itertuples(index=False), existing.product_key)])
    out[newm.values].to_sql("dim_product", con, if_exists="append", index=False)
    return int(newm.sum()), changed

def update_customer_dim(s, batch_id):
    """SCD Type 2 on customer country. New version whenever a customer's invoice country changes."""
    ev = s[s.status.isin(["OK", "RETURN"]) & s.customer_id.notna()][["customer_id", "ts", "invoice_no", "country_raw"]]
    ev = ev.assign(country=ev.country_raw.map(country_lookup.country_name).fillna("Unknown")) \
           .sort_values(["customer_id", "ts", "invoice_no"]).drop_duplicates(["customer_id", "invoice_no"])
    ev = ev[ev.country != ev.groupby("customer_id").country.shift()]          # keep change points only
    dim = q("SELECT * FROM dim_customer WHERE customer_key <> -1")
    cur = dim[dim.is_current == 1].set_index("customer_id")
    next_key = int(dim.customer_key.max()) + 1 if len(dim) else 1
    first_buy = s[s.status == "OK"].dropna(subset=["customer_id"]).groupby("customer_id").ts.min()
    new_rows, closes, n_new_cust, n_changes = [], [], 0, 0
    for cid, g in ev.groupby("customer_id", sort=False):
        g = g.itertuples(index=False)
        prev_country = cur.loc[cid, "country_name"] if cid in cur.index else None
        version = int(cur.loc[cid, "version_no"]) if cid in cur.index else 0
        prev_key = int(cur.loc[cid, "customer_key"]) if cid in cur.index else None
        if prev_key is None: n_new_cust += 1
        for e in g:
            if e.country == prev_country:
                continue
            vf = e.ts.strftime("%Y-%m-%d %H:%M:%S")
            if prev_key is not None:
                closes.append((vf, prev_key)); n_changes += 1
            version += 1
            new_rows.append(dict(customer_key=next_key, customer_id=cid, customer_type="Registered", country_name=e.country,
                                 version_no=version, valid_from=vf, valid_to="9999-12-31 23:59:59", is_current=1, load_batch_id=batch_id))
            prev_key, prev_country, next_key = next_key, e.country, next_key + 1
    # close superseded versions (valid_to = valid_from of the new version, half-open interval)
    for vf, k in closes:
        con.execute("UPDATE dim_customer SET valid_to = ?, is_current = 0 WHERE customer_key = ?", (vf, k))
    nr = pd.DataFrame(new_rows)
    if len(nr):
        # a version closed inside this same batch must be flagged not-current
        last_key = nr.groupby("customer_id").customer_key.transform("max")
        nr["is_current"] = (nr.customer_key == last_key).astype(int)
        nxt = nr.sort_values("customer_key").groupby("customer_id").valid_from.shift(-1)
        nr["valid_to"] = nxt.fillna("9999-12-31 23:59:59")
        nr.to_sql("dim_customer", con, if_exists="append", index=False)
    # Type 1 attributes : first purchase date & cohort (overwrite on all versions)
    fb = q("SELECT customer_id, first_purchase_date FROM dim_customer WHERE customer_key <> -1").drop_duplicates("customer_id")
    fb = fb.set_index("customer_id").first_purchase_date
    upd = []
    for cid, ts in first_buy.items():
        d = ts.strftime("%Y-%m-%d")
        if cid in fb.index and (pd.isna(fb[cid]) or d < fb[cid]):
            upd.append((d, d[:7], cid))
    con.executemany("UPDATE dim_customer SET first_purchase_date = ?, cohort_month = ? WHERE customer_id = ?", upd)
    return n_new_cust, n_changes

def build_facts(s, batch_id):
    ok = s[s.status.isin(["OK", "RETURN"])].copy()
    # R08 Completeness – missing description -> taken from product master (dim_product)
    miss = int(ok.desc_clean.isna().sum())
    log_dq(batch_id, "R08", "Missing Description imputed from product master (safeguard; NULL names in this data all have price 0 so R04 catches them first)", "Completeness",
           "stg_retail_sales", len(ok), miss, "FIX", "ชื่อสินค้าดึงจาก dim_product ด้วย StockCode ทำให้ไม่ต้องทิ้งยอดขายที่ถูกต้อง")
    # R09 Completeness – no customer id -> Unknown member
    nocust = int(ok.customer_id.isna().sum())
    log_dq(batch_id, "R09", "Missing Customer ID mapped to Unknown customer (key -1)", "Completeness", "stg_retail_sales",
           len(ok), nocust, "DEFAULT_UNKNOWN", "เป็นยอดขายจริงของลูกค้าที่ไม่ลงทะเบียน (~15% ของรายได้) ถ้าทิ้งจะทำให้ยอดรวมต่ำกว่าความจริง")
    prod = q("SELECT product_key, stock_code FROM dim_product").set_index("stock_code").product_key
    ok["product_key"] = ok.stock_code.map(prod).fillna(-1).astype(int)
    ok["country_key"] = ok.country_raw.map(country_lookup.country_key).fillna(-1).astype(int)
    ok["date_key"] = ok.ts.dt.strftime("%Y%m%d").astype(int)
    ok["time_key"] = (ok.ts.dt.hour * 100 + ok.ts.dt.minute).astype(int)
    # SCD2 lookup: version valid at invoice time
    ver = q("SELECT customer_key, customer_id, valid_from FROM dim_customer WHERE customer_key <> -1")
    ver["valid_from"] = pd.to_datetime(ver.valid_from).astype("datetime64[us]")
    ver["customer_id"] = ver.customer_id.astype(object)
    reg = ok[ok.customer_id.notna()].sort_values("ts")[["stg_id", "customer_id", "ts"]]
    reg["customer_id"] = reg.customer_id.astype(object)
    reg["ts"] = reg.ts.astype("datetime64[us]")
    reg = pd.merge_asof(reg, ver.sort_values("valid_from"), left_on="ts", right_on="valid_from", by="customer_id", direction="backward")
    ok["customer_key"] = ok.stg_id.map(reg.set_index("stg_id").customer_key).fillna(-1).astype(int)
    # FX : GBP -> USD -> local currency of the customer's country
    fx = q("SELECT rate_date, currency_code, units_per_usd FROM ref_fx_daily")
    fxp = fx.pivot(index="rate_date", columns="currency_code", values="units_per_usd")
    d = ok.ts.dt.strftime("%Y-%m-%d")
    ok["usd_per_gbp"] = (1.0 / fxp["GBP"]).reindex(d).values
    ccy = ok.country_key.map(dim_country.set_index("country_key").currency_code)
    fx_long = fx.set_index(["rate_date", "currency_code"]).units_per_usd
    local_rate = fx_long.reindex(pd.MultiIndex.from_arrays([d, ccy.fillna("NA")])).values
    ok["amount_gbp"] = (ok.quantity.abs() * ok.unit_price).round(2)
    ok["amount_usd"] = (ok.amount_gbp * ok.usd_per_gbp).round(2)
    ok["amount_local"] = np.where(ccy == "GBP", ok.amount_gbp, (ok.amount_usd * local_rate).round(2))
    ok["line_no"] = ok.groupby("invoice_no").cumcount() + 1

    sales = ok[ok.status == "OK"]
    fs = pd.DataFrame({"invoice_no": sales.invoice_no, "invoice_line_no": sales.line_no, "date_key": sales.date_key,
                       "time_key": sales.time_key, "customer_key": sales.customer_key, "product_key": sales.product_key,
                       "country_key": sales.country_key, "quantity": sales.quantity, "unit_price_gbp": sales.unit_price,
                       "line_amount_gbp": sales.amount_gbp, "usd_per_gbp": sales.usd_per_gbp.round(6),
                       "line_amount_usd": sales.amount_usd, "line_amount_local": sales.amount_local, "load_batch_id": batch_id})
    ret = ok[ok.status == "RETURN"]
    fr = pd.DataFrame({"credit_note_no": ret.invoice_no, "credit_line_no": ret.line_no, "date_key": ret.date_key,
                       "time_key": ret.time_key, "customer_key": ret.customer_key, "product_key": ret.product_key,
                       "country_key": ret.country_key, "return_quantity": ret.quantity.abs(), "unit_price_gbp": ret.unit_price,
                       "return_amount_gbp": ret.amount_gbp, "return_amount_usd": ret.amount_usd, "load_batch_id": batch_id})
    fs.to_sql("fact_sales", con, if_exists="append", index=False, chunksize=50000)
    fr.to_sql("fact_returns", con, if_exists="append", index=False, chunksize=50000)
    return len(fs), len(fr)

def run_batch(batch_id, sheet, batch_type):
    started = now(); t = time.time()
    n_ext = extract_retail(batch_id, sheet)
    s = transform_batch(batch_id)
    quar = s[s.status == "QUAR"]
    qcols = ["stg_id", "load_batch_id", "rule_id", "invoice_raw", "stock_code_raw", "description_raw", "quantity_raw",
             "invoice_ts_raw", "price_raw", "customer_id_raw", "country_raw"]
    reason = {"R03": "Test/adjustment/bad-debt code", "R04": "Unit price <= 0", "R05": "Quantity sign vs document type",
              "R06": "Reversed bulk error order"}
    quar[qcols].assign(reason=quar.rule_id.map(reason), quarantined_at=now()).to_sql("quarantine_sales", con, if_exists="append", index=False)
    n_new_prod, n_renamed = update_product_dim(s, batch_id)
    n_new_cust, n_changes = update_customer_dim(s, batch_id)
    n_sales, n_ret = build_facts(s, batch_id)
    loaded_invoices.update(s.loc[s.status != "DROP", "invoice_no"].unique())
    dropped = s[s.status == "DROP"]
    batch_log(batch_id, batch_type=batch_type, source_desc=f"{RAW_XLSX.name} [{sheet}]", rows_extracted=n_ext,
              rows_loaded_sales=n_sales, rows_loaded_returns=n_ret, rows_quarantined=len(quar), rows_dropped_dup=len(dropped),
              watermark_from=s.ts.min().strftime("%Y-%m-%d %H:%M:%S"), watermark_to=s.ts.max().strftime("%Y-%m-%d %H:%M:%S"),
              started_at=started, finished_at=now())
    CONTROL[batch_id] = dict(dropped_amount=float((dropped.quantity * dropped.unit_price).sum()),
                             dropped_qty=int(dropped.quantity.sum()),
                             ok_invoices=int(s.loc[s.status == "OK", "invoice_no"].nunique()))
    print(f"Batch {batch_id} ({batch_type}) {sheet}: extracted={n_ext:,} sales={n_sales:,} returns={n_ret:,} "
          f"quarantine={len(quar):,} dropped={len(dropped):,} | products new={n_new_prod} renamed(SCD1)={n_renamed} | "
          f"customers new={n_new_cust} country-changes(SCD2)={n_changes} | {time.time()-t:.0f}s")
    return s

CONTROL = {}
# Unknown members for product & customer
pd.DataFrame([dict(product_key=-1, stock_code="UNKNOWN", product_name="Unknown product", category="Unknown",
                   product_type="Unknown", is_merchandise=0, description_variants=0, first_seen_date=None, last_seen_date=None,
                   updated_batch_id=0)]).to_sql("dim_product", con, if_exists="append", index=False)
pd.DataFrame([dict(customer_key=-1, customer_id="UNKNOWN", customer_type="Guest / Unknown", country_name="Unknown",
                   first_purchase_date=None, cohort_month=None, version_no=1, valid_from="1900-01-01 00:00:00",
                   valid_to="9999-12-31 23:59:59", is_current=1, load_batch_id=0)]).to_sql("dim_customer", con, if_exists="append", index=False)

# %% [markdown]
# ## ขั้นที่ 3–6 รันจริง: Initial Load (Batch 1) แล้ว Incremental Load (Batch 2)

# %%
sheets = list(xl_sheets)
s1 = run_batch(1, sheets[0], "INITIAL")

# %%
s2 = run_batch(2, sheets[1], "INCREMENTAL")
con.commit()
display(q("SELECT * FROM etl_batch_log"))

# %% [markdown]
# ### DQ Log และตาราง Quarantine

# %%
dq_log = pd.DataFrame(DQ_ROWS)
dq_log.to_sql("dq_log", con, if_exists="append", index=False)
dq_summary = dq_log.groupby(["rule_id", "rule_name", "dq_dimension", "action_taken"], as_index=False, sort=False) \
                   .agg(rows_affected=("rows_affected", "sum"), rationale=("rationale", "first"))
dq_summary = dq_summary.sort_values("rule_id", key=lambda s: s.str[1:].astype(int))
dq_summary.to_csv(EVID / "step4_dq_log_summary.csv", index=False, encoding="utf-8-sig")
display(dq_summary)
display(q("SELECT rule_id, reason, COUNT(*) rows_quarantined, ROUND(SUM(CAST(quantity_raw AS REAL)*CAST(price_raw AS REAL)),2) amount_gbp FROM quarantine_sales GROUP BY 1,2"))
display(q("SELECT rule_id, invoice_raw, stock_code_raw, description_raw, quantity_raw, price_raw, invoice_ts_raw FROM quarantine_sales WHERE rule_id='R06'"))

# %% [markdown]
# ## ขั้นที่ 6 — SCD Type 2 หลักฐาน (dim_customer)
# **dim_customer** ติดตามประเทศของลูกค้าแบบ Type 2 (ลูกค้า B2B ย้ายสาขา/ที่อยู่จัดส่ง → ยอดขายในอดีตต้องอยู่กับประเทศเดิม)

# %%
scd_stats = q("""SELECT COUNT(DISTINCT customer_id) customers, COUNT(*) versions,
                 SUM(CASE WHEN version_no>1 THEN 1 ELSE 0 END) extra_versions,
                 COUNT(DISTINCT CASE WHEN version_no>1 THEN customer_id END) customers_with_history
                 FROM dim_customer WHERE customer_key<>-1""")
display(scd_stats)
scd_example = q("""SELECT customer_key, customer_id, country_name, version_no, valid_from, valid_to, is_current, load_batch_id
                   FROM dim_customer WHERE customer_id IN ('12370','12413','12745','12652') ORDER BY customer_id, version_no""")
scd_example.to_csv(EVID / "step6_scd2_examples.csv", index=False, encoding="utf-8-sig")
display(scd_example)
display(q("""SELECT f.invoice_no, d.full_date, dc.customer_id, dc.version_no, dc.country_name AS customer_version_country, c.country_name AS invoice_country
             FROM fact_sales f JOIN dim_customer dc ON dc.customer_key=f.customer_key
             JOIN dim_date d ON d.date_key=f.date_key JOIN dim_country c ON c.country_key=f.country_key
             WHERE dc.customer_id='12370' GROUP BY f.invoice_no ORDER BY d.full_date"""))

scd_choice = pd.DataFrame([
    ["dim_date", "Type 0", "ปฏิทินเป็นข้อเท็จจริงที่ไม่เปลี่ยน"],
    ["dim_time", "Type 0", "ชั่วโมง/นาทีไม่เปลี่ยน"],
    ["dim_country", "Type 1", "ชื่อ/ภูมิภาคเปลี่ยนน้อยมากและเป็นการแก้ให้ถูก (เช่น Czech Republic→Czechia) ไม่ต้องเก็บประวัติ; สกุลเงินในอดีตแก้ด้วยกฎ R13"],
    ["dim_product", "Type 1", "ชื่อสินค้าที่ต่างกันส่วนใหญ่เป็นการพิมพ์ต่างกัน/ตัวพิมพ์ ไม่ใช่สินค้าใหม่ ใช้ชื่อที่พบบ่อยที่สุดเขียนทับ"],
    ["dim_customer", "Type 2 (country) + Type 1 (first_purchase_date, cohort)", "ประเทศของลูกค้าเปลี่ยนจริง 13+ ราย ยอดขายในอดีตต้องผูกกับประเทศ ณ เวลานั้น (as-was) ส่วนวันซื้อครั้งแรกเป็นค่าที่ถูกต้องเพียงค่าเดียว"],
], columns=["dimension", "scd_type", "reason"])
scd_choice.to_csv(EVID / "step6_scd_choice.csv", index=False, encoding="utf-8-sig")
display(scd_choice)

# %% [markdown]
# ## ขั้นที่ 7 — Load & Reconciliation
# ตรวจกระทบยอด: จำนวนแถว, ยอดเงิน, จำนวนสินค้า, FK ที่หลุด, ความถูกต้องของ SCD2, Grain และ FX coverage

# %%
checks = []
def check(name, expected, actual, tol=0.0):
    ok = abs(float(expected) - float(actual)) <= tol if isinstance(expected, (int, float, np.integer, np.floating)) else expected == actual
    checks.append(dict(check=name, expected=expected, actual=actual, result="PASS" if ok else "FAIL"))

bl = q("SELECT * FROM etl_batch_log WHERE load_batch_id>0")
check("C01 Rows: Excel source = staged rows", len(raw_retail), q("SELECT COUNT(*) n FROM stg_retail_sales").n[0])
for _, b in bl.iterrows():
    check(f"C02 Batch {b.load_batch_id} rows: extracted = sales + returns + quarantine + dropped", b.rows_extracted,
          b.rows_loaded_sales + b.rows_loaded_returns + b.rows_quarantined + b.rows_dropped_dup)
check("C03 Rows: fact_sales = SUM(batch sales)", bl.rows_loaded_sales.sum(), q("SELECT COUNT(*) n FROM fact_sales").n[0])
check("C04 Rows: fact_returns = SUM(batch returns)", bl.rows_loaded_returns.sum(), q("SELECT COUNT(*) n FROM fact_returns").n[0])
stg_amt = q("SELECT SUM(CAST(quantity_raw AS REAL)*CAST(price_raw AS REAL)) v FROM stg_retail_sales").v[0]
fs_amt = q("SELECT SUM(line_amount_gbp) v FROM fact_sales").v[0]
fr_amt = q("SELECT SUM(return_amount_gbp) v FROM fact_returns").v[0]
qu_amt = q("SELECT SUM(CAST(quantity_raw AS REAL)*CAST(price_raw AS REAL)) v FROM quarantine_sales").v[0]
dr_amt = sum(c["dropped_amount"] for c in CONTROL.values())
check("C05 Amount (GBP): staging = sales - returns + quarantine + dropped", round(stg_amt, 2), round(fs_amt - fr_amt + qu_amt + dr_amt, 2), tol=1.0)
stg_qty = q("SELECT SUM(CAST(quantity_raw AS INTEGER)) v FROM stg_retail_sales").v[0]
bal_qty = (q("SELECT SUM(quantity) v FROM fact_sales").v[0] - q("SELECT SUM(return_quantity) v FROM fact_returns").v[0]
           + q("SELECT SUM(CAST(quantity_raw AS INTEGER)) v FROM quarantine_sales").v[0] + sum(c["dropped_qty"] for c in CONTROL.values()))
check("C06 Quantity: staging = sales - returns + quarantine + dropped", int(stg_qty), int(bal_qty))
check("C07 Distinct sales invoices = OK invoices from transform", sum(c["ok_invoices"] for c in CONTROL.values()),
      q("SELECT COUNT(DISTINCT invoice_no) n FROM fact_sales").n[0])
for fact in ("fact_sales", "fact_returns"):
    for dim, key in (("dim_date", "date_key"), ("dim_time", "time_key"), ("dim_customer", "customer_key"),
                     ("dim_product", "product_key"), ("dim_country", "country_key")):
        n = q(f"SELECT COUNT(*) n FROM {fact} f LEFT JOIN {dim} d ON d.{key}=f.{key} WHERE d.{key} IS NULL").n[0]
        check(f"C08 Orphan FK {fact}.{key} -> {dim}", 0, n)
check("C09 Unknown product key used (should be 0)", 0, q("SELECT COUNT(*) n FROM fact_sales WHERE product_key=-1").n[0])
check("C10 SCD2: exactly one current row per customer", 0,
      q("SELECT COUNT(*) n FROM (SELECT customer_id FROM dim_customer GROUP BY customer_id HAVING SUM(is_current)<>1)").n[0])
check("C11 SCD2: no overlapping validity intervals", 0, q("""SELECT COUNT(*) n FROM dim_customer a JOIN dim_customer b
      ON a.customer_id=b.customer_id AND a.customer_key<b.customer_key AND a.valid_from<b.valid_to AND b.valid_from<a.valid_to""").n[0])
check("C12 SCD2: fact country = customer version country (registered)", 0, q("""SELECT COUNT(*) n FROM fact_sales f
      JOIN dim_customer dc ON dc.customer_key=f.customer_key JOIN dim_country c ON c.country_key=f.country_key
      WHERE f.customer_key<>-1 AND dc.country_name<>c.country_name""").n[0])
check("C13 Grain: no duplicate (invoice_no, invoice_line_no)", 0,
      q("SELECT COUNT(*) n FROM (SELECT invoice_no, invoice_line_no FROM fact_sales GROUP BY 1,2 HAVING COUNT(*)>1)").n[0])
check("C14 FX coverage: every sale has USD amount", 0, q("SELECT COUNT(*) n FROM fact_sales WHERE line_amount_usd IS NULL").n[0])
check("C15 No cross-batch invoice loaded twice", 0, q("""SELECT COUNT(*) n FROM (SELECT invoice_no FROM fact_sales
      GROUP BY invoice_no HAVING COUNT(DISTINCT load_batch_id)>1)""").n[0])
check("C16 Fact sales rows >= 10,000 and >= 1 year", "True",
      str(q("SELECT COUNT(*) n, MAX(date_key)-MIN(date_key) span FROM fact_sales").pipe(lambda d: d.n[0] >= 10000 and d.span[0] >= 10000)))
recon = pd.DataFrame(checks)
recon.to_csv(EVID / "step7_reconciliation.csv", index=False, encoding="utf-8-sig")
display(recon)
assert (recon.result == "PASS").all(), "Reconciliation failed"
print(f"ALL {len(recon)} RECONCILIATION CHECKS PASSED")

# %% [markdown]
# ## ขั้นที่ 8 — Data Mart & Aggregate Table (+ Snowflake variant สำหรับส่วนท้าทาย)

# %%
con.executescript((SQL / "02_marts.sql").read_text(encoding="utf-8"))
con.commit()

def timed(sql, n=5):
    t = time.perf_counter()
    for _ in range(n): con.execute(sql).fetchall()
    return (time.perf_counter() - t) / n * 1000

q_fact = """SELECT d.year_month, c.country_name, SUM(f.line_amount_gbp) FROM fact_sales f
            JOIN dim_date d ON d.date_key=f.date_key JOIN dim_country c ON c.country_key=f.country_key GROUP BY 1,2"""
q_agg = """SELECT a.year_month, c.country_name, SUM(a.revenue_gbp) FROM agg_sales_month_country_category a
           JOIN dim_country c ON c.country_key=a.country_key GROUP BY 1,2"""
size = pd.DataFrame([
    dict(object="fact_sales (grain: invoice line)", type="Fact table", rows=q("SELECT COUNT(*) n FROM fact_sales").n[0],
         query_ms=round(timed(q_fact, 3), 1)),
    dict(object="agg_sales_month_country_category", type="Aggregate table", rows=q("SELECT COUNT(*) n FROM agg_sales_month_country_category").n[0],
         query_ms=round(timed(q_agg), 1)),
    dict(object="vw_mart_sales_monthly", type="Data mart (view)", rows=q("SELECT COUNT(*) n FROM vw_mart_sales_monthly").n[0], query_ms=None),
    dict(object="vw_mart_customer", type="Data mart (view)", rows=q("SELECT COUNT(*) n FROM vw_mart_customer").n[0], query_ms=None),
])
size["reduction_vs_fact"] = (size.rows[0] / size.rows).round(1).astype(str) + "x"
check_agg = q("SELECT ROUND((SELECT SUM(revenue_gbp) FROM agg_sales_month_country_category) - (SELECT SUM(line_amount_gbp) FROM fact_sales),2) d").d[0]
print("Aggregate vs fact revenue difference (GBP):", check_agg)
size.to_csv(EVID / "step8_mart_size.csv", index=False, encoding="utf-8-sig")
display(size)
display(q("SELECT * FROM vw_mart_sales_monthly ORDER BY revenue_gbp DESC LIMIT 5"))
display(q("SELECT * FROM vw_mart_customer ORDER BY monetary_gbp DESC LIMIT 5"))

# Challenge: Star vs Snowflake (same question: revenue by region)
q_star = """SELECT c.region, SUM(f.line_amount_gbp) FROM fact_sales f JOIN dim_country c ON c.country_key=f.country_key GROUP BY 1"""
q_snow = """SELECT r.region, SUM(f.line_amount_gbp) FROM fact_sales f JOIN sf_dim_country c ON c.country_key=f.country_key
            JOIN sf_dim_subregion s ON s.subregion_key=c.subregion_key JOIN sf_dim_region r ON r.region_key=s.region_key GROUP BY 1"""
same = q(q_star).sort_values("region").reset_index(drop=True).round(2).equals(q(q_snow).sort_values("region").reset_index(drop=True).round(2))
star_snow = pd.DataFrame([
    dict(schema="Star", tables_joined=2, dim_tables_for_country=1, avg_query_ms=round(timed(q_star, 3), 1), same_result=same),
    dict(schema="Snowflake", tables_joined=4, dim_tables_for_country=3, avg_query_ms=round(timed(q_snow, 3), 1), same_result=same)])
star_snow.to_csv(EVID / "challenge_star_vs_snowflake.csv", index=False, encoding="utf-8-sig")
display(star_snow)

# %% [markdown]
# ## ขั้นที่ 9 — OLAP Queries (อ่านจาก `sql/03_olap.sql`)

# %%
olap_text = (SQL / "03_olap.sql").read_text(encoding="utf-8")
blocks = re.split(r"(?m)^-- @", olap_text)[1:]
OLAP = {}
olap_index = []
for b in blocks:
    header, sql = b.split("\n", 1)
    qid, title, op, bqs = [x.strip() for x in header.split("|")]
    res = q(sql)
    OLAP[qid] = res
    res.to_csv(EVID / f"step9_{qid}.csv", index=False, encoding="utf-8-sig")
    olap_index.append(dict(query=qid, title=title, olap_operation=op, answers=bqs, result_rows=len(res)))
    print(f"\n=== {qid} | {title} | {op} | {bqs}")
    display(res.head(15))
olap_index = pd.DataFrame(olap_index)
olap_index.to_csv(EVID / "step9_olap_index.csv", index=False, encoding="utf-8-sig")
display(olap_index)

# %% [markdown]
# ## ส่วนท้าทาย — Data Mining: RFM + K-Means segmentation (ต่อยอดจาก vw_mart_customer)

# %%
rfm = q("SELECT customer_id, recency_days, frequency, monetary_gbp FROM vw_mart_customer WHERE monetary_gbp > 0")
try:
    from sklearn.cluster import KMeans
    from sklearn.preprocessing import StandardScaler
    X = StandardScaler().fit_transform(np.log1p(rfm[["recency_days", "frequency", "monetary_gbp"]]))
    rfm["cluster"] = KMeans(n_clusters=4, n_init=10, random_state=42).fit_predict(X)
except ImportError:   # fallback: quantile-based RFM score
    score = (rfm.frequency.rank(pct=True) + rfm.monetary_gbp.rank(pct=True) - rfm.recency_days.rank(pct=True))
    rfm["cluster"] = pd.qcut(score, 4, labels=False)
prof = rfm.groupby("cluster").agg(customers=("customer_id", "count"), recency_days=("recency_days", "median"),
                                  frequency=("frequency", "median"), monetary_gbp=("monetary_gbp", "median"),
                                  revenue_gbp=("monetary_gbp", "sum")).reset_index()
# name clusters from their profile: highest spend = Champions, longest recency = Lost,
# of the remaining two the more recent = New/Promising, the other = At risk
champ = prof.loc[prof.monetary_gbp.idxmax(), "cluster"]
lost = prof.loc[prof[prof.cluster != champ].recency_days.idxmax(), "cluster"]
rest = prof[~prof.cluster.isin([champ, lost])].sort_values("recency_days")
names = ["Champions (VIP)", "New / Promising", "At risk (lapsing)", "Lost / One-off"]
seg_map = {champ: names[0], rest.cluster.iloc[0]: names[1], rest.cluster.iloc[1]: names[2], lost: names[3]}
rfm["segment"] = rfm.cluster.map(seg_map)
seg = rfm.groupby("segment").agg(customers=("customer_id", "count"), median_recency_days=("recency_days", "median"),
                                 median_orders=("frequency", "median"), median_spend_gbp=("monetary_gbp", "median"),
                                 revenue_gbp=("monetary_gbp", "sum")).reindex(names).reset_index()
seg["revenue_share_pct"] = (100 * seg.revenue_gbp / seg.revenue_gbp.sum()).round(1)
seg["revenue_gbp"] = seg.revenue_gbp.round(0)
seg.to_csv(EVID / "challenge_rfm_segments.csv", index=False, encoding="utf-8-sig")
rfm[["customer_id", "segment"]].to_sql("dm_customer_segment", con, if_exists="replace", index=False)
display(seg)

# %% [markdown]
# ## ขั้นที่ 10 — Export (CSV ทุก Fact/Dimension) และสร้าง Dashboard (HTML)

# %%
for t in ["dim_date", "dim_time", "dim_country", "dim_product", "dim_customer", "fact_sales", "fact_returns",
          "agg_sales_month_country_category", "dq_log", "quarantine_sales", "ref_fx_daily"]:
    q(f"SELECT * FROM {t}").to_csv(CSV_OUT / f"{t}.csv", index=False, encoding="utf-8-sig")
print("CSV exported:", sorted(p.name for p in CSV_OUT.glob("*.csv")))

# ---- dashboard data (aggregated, embedded in a single HTML file) ----
cube = q("""SELECT a.year_month ym, c.country_name country, c.region, c.market_type mkt, c.iso3, a.category cat,
                   ROUND(SUM(a.revenue_gbp),2) rev, ROUND(SUM(a.revenue_usd),2) usd, SUM(a.units) units,
                   ROUND(SUM(a.returned_gbp),2) ret
            FROM agg_sales_month_country_category a JOIN dim_country c ON c.country_key=a.country_key
            JOIN (SELECT DISTINCT category, is_merchandise FROM dim_product) p ON p.category=a.category
            WHERE p.is_merchandise=1 GROUP BY 1,2,3,4,5,6""")
orders = q("""SELECT d.year_month ym, c.country_name country, COUNT(DISTINCT f.invoice_no) orders,
                     COUNT(DISTINCT CASE WHEN f.customer_key<>-1 THEN dc.customer_id END) customers,
                     COUNT(DISTINCT CASE WHEN dc.cohort_month=d.year_month THEN dc.customer_id END) new_customers,
                     ROUND(SUM(f.line_amount_gbp),2) gross
              FROM fact_sales f JOIN dim_date d ON d.date_key=f.date_key JOIN dim_country c ON c.country_key=f.country_key
              JOIN dim_customer dc ON dc.customer_key=f.customer_key GROUP BY 1,2""")
prod_y = q("""SELECT d.year_num y, c.country_name country, p.stock_code code, p.product_name name, p.category cat,
                     ROUND(SUM(f.line_amount_gbp),2) rev, SUM(f.quantity) units
              FROM fact_sales f JOIN dim_date d ON d.date_key=f.date_key JOIN dim_product p ON p.product_key=f.product_key
              JOIN dim_country c ON c.country_key=f.country_key WHERE p.is_merchandise=1 GROUP BY 1,2,3,4,5""")
top_codes = set(prod_y.groupby("code").rev.sum().nlargest(300).index)
prod_y = prod_y[prod_y.code.isin(top_codes)]
heat = q("""SELECT d.year_num y, c.country_name country, d.day_of_week dow, t.hour_num h, COUNT(DISTINCT f.invoice_no) orders
            FROM fact_sales f JOIN dim_date d ON d.date_key=f.date_key JOIN dim_time t ON t.time_key=f.time_key
            JOIN dim_country c ON c.country_key=f.country_key GROUP BY 1,2,3,4""")
cust = q("""SELECT CAST(d.year_num AS TEXT) y, c.country_name country, COUNT(DISTINCT dc.customer_id) customers
            FROM fact_sales f JOIN dim_date d ON d.date_key=f.date_key JOIN dim_country c ON c.country_key=f.country_key
            JOIN dim_customer dc ON dc.customer_key=f.customer_key WHERE f.customer_key<>-1 GROUP BY 1,2
            UNION ALL
            SELECT 'All', c.country_name, COUNT(DISTINCT dc.customer_id) FROM fact_sales f
            JOIN dim_country c ON c.country_key=f.country_key JOIN dim_customer dc ON dc.customer_key=f.customer_key
            WHERE f.customer_key<>-1 GROUP BY 2""")
seg_d = seg[["segment", "customers", "revenue_gbp", "revenue_share_pct"]]

# ---- Insights computed from the OLAP results (numbers stay in sync with the data) ----
m2 = OLAP["Q02"].set_index("year_month").revenue_gbp
r10 = m2[[f"2010-{i:02d}" for i in range(1, 12)]].sum(); r11 = m2[[f"2011-{i:02d}" for i in range(1, 12)]].sum()
peak11 = m2[["2011-09", "2011-10", "2011-11"]].sum() / r11 * 100
q4 = OLAP["Q04"].set_index("country_name")
q5 = OLAP["Q05"]; top2 = q5.head(2)
pareto = q(f"""WITH pr AS (SELECT p.product_key, SUM(f.line_amount_gbp) r FROM fact_sales f JOIN dim_product p ON p.product_key=f.product_key
             JOIN dim_date d ON d.date_key=f.date_key WHERE p.is_merchandise=1 AND d.year_num=2011 GROUP BY 1),
             c AS (SELECT r, SUM(r) OVER (ORDER BY r DESC ROWS UNBOUNDED PRECEDING)/SUM(r) OVER () cs FROM pr)
             SELECT SUM(CASE WHEN cs<=0.8 THEN 1 ELSE 0 END) n80, COUNT(*) n FROM c""")
q8 = OLAP["Q08"]; ret_share11 = q8[q8.year_month.str.startswith("2011")].returning_rev_share_pct.mean()
q9 = OLAP["Q09"]; q10 = OLAP["Q10"]; q11 = OLAP["Q11"]; q12 = OLAP["Q12"].set_index("day_name")
champ = seg.set_index("segment").loc["Champions (VIP)"]
insights = [
  {"tag": "BQ1 · ฤดูกาล", "text": f"ก.ย.–พ.ย. ทำรายได้ <b>{peak11:.0f}%</b> ของยอด ม.ค.–พ.ย. 2011 โดย พ.ย. สูงสุด (£{m2['2011-11']/1e6:.2f}M) "
                                 f"→ <b>สั่งสต็อกหมวด Christmas/Candles ให้ครบภายใน ส.ค.</b> และวางงบการตลาดก่อนพีค"},
  {"tag": "BQ1 · การเติบโต", "text": f"ยอดขาย ม.ค.–พ.ย. 2011 โต <b>{100*(r11-r10)/r10:+.1f}%</b> จากปีก่อน ขณะที่ UK โตเพียง "
                                   f"{q4.loc['United Kingdom','growth_pct']:+.1f}% → การเติบโตมาจาก<b>ตลาดต่างประเทศ</b> ควรตั้งเป้าแยกตลาด"},
  {"tag": "BQ2 · ตลาดต่างประเทศ", "text": f"Australia โต <b>{q4.loc['Australia','growth_pct']:+.0f}%</b>, France {q4.loc['France','growth_pct']:+.0f}%, "
        f"Spain {q4.loc['Spain','growth_pct']:+.0f}% แต่ Ireland {q4.loc['Ireland','growth_pct']:+.0f}% · Netherlands/Ireland มีลูกค้าไม่ถึง 10 รายแต่ยอดสูงสุด "
        f"→ <b>ทำ Key-account ดูแลผู้ค้าส่งรายใหญ่</b> และขยายตลาดออสเตรเลีย/ฝรั่งเศส"},
  {"tag": "BQ3 · สินค้า", "text": f"{top2.category.iloc[0]} + {top2.category.iloc[1]} = <b>{top2.share_2011_pct.sum():.0f}%</b> ของรายได้ 2011 · "
        f"สินค้า {int(pareto.n80[0]):,} จาก {int(pareto.n[0]):,} รายการ (<b>{100*pareto.n80[0]/pareto.n[0]:.0f}%</b>) สร้างรายได้ 80% "
        f"→ <b>ล็อกสต็อกตัวท็อป</b> ไม่ให้ขาด และทบทวนสินค้าหางยาวที่ขายน้อย"},
  {"tag": "BQ4 · ลูกค้า", "text": f"ปี 2011 รายได้จากลูกค้าเดิมเฉลี่ย <b>{ret_share11:.0f}%</b> ต่อเดือน และลูกค้า Top 10% สร้างรายได้ <b>{q9.share_pct.iloc[0]:.0f}%</b> · "
        f"กลุ่ม Champions {int(champ.customers):,} ราย = {champ.revenue_share_pct:.0f}% ของรายได้ → <b>โปรแกรม Loyalty/ส่วนลดขายส่ง</b> และติดตามกลุ่ม At-risk"},
  {"tag": "BQ5–6 · การคืนสินค้าและเวลา", "text": f"หมวด {q10.category.iloc[0]} มีอัตรายกเลิกสูงสุด {q10.return_rate_pct.iloc[0]:.1f}% · "
        f"{q11.country_name.iloc[0]} {q11.return_rate_pct.iloc[0]:.0f}% และ {q11.country_name.iloc[1]} {q11.return_rate_pct.iloc[1]:.0f}% "
        f"สูงกว่า UK ({q11.set_index('country_name').return_rate_pct['United Kingdom']:.1f}%) → <b>ตรวจสาเหตุการยกเลิกรายลูกค้า/ขนส่ง</b> · "
        f"ออเดอร์มากสุดวัน{dict(Monday='จันทร์',Tuesday='อังคาร',Wednesday='พุธ',Thursday='พฤหัสบดี',Friday='ศุกร์',Sunday='อาทิตย์')[q12.total_orders.idxmax()]} "
        f"ช่วง 12–17 น. และแทบไม่มีออเดอร์วันเสาร์ → <b>เพิ่มกำลังคนแพ็กของช่วงบ่ายวันธรรมดา</b> และส่งอีเมลแคมเปญช่วงเช้า"},
]
pd.DataFrame(insights).to_csv(EVID / "step10_insights.csv", index=False, encoding="utf-8-sig")
for i in insights: print("-", i["tag"], "|", re.sub("<[^>]+>", "", i["text"]))
fx_m = q("""SELECT substr(rate_date,1,7) ym, ROUND(AVG(1.0/units_per_usd),4) usd_per_gbp FROM ref_fx_daily
            WHERE currency_code='GBP' GROUP BY 1""")
meta = dict(generated=now(), fact_rows=int(q("SELECT COUNT(*) n FROM fact_sales").n[0]),
            return_rows=int(q("SELECT COUNT(*) n FROM fact_returns").n[0]),
            recon_pass=f"{(recon.result=='PASS').sum()}/{len(recon)}",
            quarantined=int(q("SELECT COUNT(*) n FROM quarantine_sales").n[0]))
def pack(df):
    return {"cols": list(df.columns), "rows": df.where(df.notna(), None).values.tolist()}
dash = {"meta": meta, "cube": pack(cube), "orders": pack(orders), "prod": pack(prod_y), "heat": pack(heat),
        "seg": pack(seg_d), "fx": pack(fx_m), "cust": pack(cust), "insights": insights}
tpl = (BASE / "dashboard" / "dashboard_template.html").read_text(encoding="utf-8")
html = tpl.replace("/*__DATA__*/null", json.dumps(dash, separators=(",", ":"), ensure_ascii=False))
vendor = BASE / "dashboard" / "vendor" / "plotly.min.js"        # inline Plotly -> dashboard works offline
if vendor.exists():
    cdn_tag = '<script src="https://cdn.jsdelivr.net/npm/plotly.js-dist-min@2.35.2/plotly.min.js"></script>'
    html = html.replace(cdn_tag, "<script>" + vendor.read_text(encoding="utf-8") + "</script>")
(BASE / "dashboard" / "dashboard.html").write_text(html, encoding="utf-8")
print(f"dashboard.html written ({len(html)/1e6:.2f} MB)")

# %%
con.commit()
summary = q("""SELECT 'fact_sales' tbl, COUNT(*) n FROM fact_sales UNION ALL SELECT 'fact_returns', COUNT(*) FROM fact_returns
     UNION ALL SELECT 'dim_customer', COUNT(*) FROM dim_customer UNION ALL SELECT 'dim_product', COUNT(*) FROM dim_product
     UNION ALL SELECT 'dim_country', COUNT(*) FROM dim_country UNION ALL SELECT 'dim_date', COUNT(*) FROM dim_date
     UNION ALL SELECT 'dim_time', COUNT(*) FROM dim_time UNION ALL SELECT 'quarantine_sales', COUNT(*) FROM quarantine_sales
     UNION ALL SELECT 'agg_sales_month_country_category', COUNT(*) FROM agg_sales_month_country_category""")
summary.to_csv(EVID / "final_table_counts.csv", index=False)
display(summary)
con.execute("VACUUM")
con.close()
print("DONE ✔  database:", DB_PATH)
