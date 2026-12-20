# CS443 Final Project — Online Retail Mini Data Warehouse

คลังข้อมูลขนาดเล็กของร้านค้าปลีกออนไลน์ของขวัญ (UK) จากข้อมูลจริง 3 แหล่ง (Excel + JSON + CSV)
ครบ 10 ขั้นตอน + ส่วนท้าทาย: Galaxy Schema, Incremental Load, Star vs Snowflake, RFM + K-Means

## วิธีรัน
```bash
pip install -r requirements.txt
jupyter notebook notebooks/CS443_DW_Pipeline.ipynb     # แล้วกด Run All
```
- รันได้ตั้งแต่ต้นจนจบโดยไม่ต้องแก้ไข (ลบและสร้าง `retail_dw.db` ใหม่ทุกครั้ง) ~1.5 นาที (มี python-calamine) หรือ ~4–5 นาที (openpyxl)
- ผลลัพธ์: `data/processed/retail_dw.db`, `data/processed/csv/*.csv`, `outputs/*.csv`, `dashboard/dashboard.html`

## โครงสร้างไฟล์
| โฟลเดอร์/ไฟล์ | เนื้อหา |
|---|---|
| `data/raw/` | ไฟล์ต้นฉบับตามที่ดาวน์โหลด + `README.md` (URL, วันที่ดาวน์โหลด, License, SHA-256) |
| `data/reference/` | ตารางอ้างอิงที่ **กลุ่มสร้างขึ้นเอง** (country mapping, category rules) |
| `data/processed/retail_dw.db` | ฐานข้อมูล SQLite: stg_*, dq_log, quarantine_sales, dim_*, fact_*, marts, aggregate |
| `data/processed/csv/` | CSV ของ Fact และ Dimension ทุกตาราง (+ dq_log, quarantine, aggregate, FX) |
| `sql/01_ddl.sql` | DDL: Staging, ETL log, DQ, Dimensions, Facts |
| `sql/02_marts.sql` | Index, Data Mart views, Aggregate table, Snowflake variant |
| `sql/03_olap.sql` | OLAP queries 13 ข้อ (Roll-up, Drill-down, Slice, Dice, Pivot, Window) |
| `notebooks/CS443_DW_Pipeline.ipynb` | Pipeline ทั้งหมด (มีไฟล์ `.py` คู่กันสำหรับอ่านโค้ด) |
| `outputs/` | หลักฐานแต่ละขั้น (profiling, DQ summary, SCD2, reconciliation, OLAP results, insights) |
| `dashboard/dashboard.html` | Dashboard (เปิดในเบราว์เซอร์ ใช้งานได้แบบออฟไลน์) |
| `report/` | รายงาน `.docx` / `.pdf` และรูปภาพ |

## ตัวเลขสำคัญ
- fact_sales 1,007,861 แถว (ธ.ค. 2009 – ธ.ค. 2011), fact_returns 19,066 แถว
- DQ 13 กฎ / 6 มิติ, Quarantine 6,109 แถว, ตัดซ้ำ 34,335 แถว
- Reconciliation ผ่าน 26/26 ข้อ
