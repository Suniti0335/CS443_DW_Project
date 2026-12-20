# Raw Data Sources (ไฟล์ต้นฉบับ ตามที่ดาวน์โหลดมา — ห้ามแก้ไข)

วันที่ดาวน์โหลด: **17 ธันวาคม 2569 (2026-12-17)**

| # | ไฟล์ | รูปแบบ | ประเภทข้อมูล | ที่มา (URL) | License |
|---|---|---|---|---|---|
| S1 | `online_retail_II.xlsx` | Excel (.xlsx) 2 ชีต | ข้อมูลจริง | ต้นฉบับ: UCI Machine Learning Repository — https://archive.ics.uci.edu/dataset/502/online+retail+ii (DOI 10.24432/C5CG6D) · ไฟล์ที่ใช้ดาวน์โหลดจากสำเนาบน GitHub: https://github.com/darealghost7/Online--retail- (commit d18da0f) | CC BY 4.0 |
| S2 | `countries.json` | JSON (nested) | ข้อมูลจริง | https://raw.githubusercontent.com/mledoze/countries/master/countries.json (โปรเจกต์ https://github.com/mledoze/countries) | ODbL 1.0 |
| S3 | `fx_daily.csv` | CSV | ข้อมูลจริง | https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv (ต้นทาง Federal Reserve Board H.10 ผ่าน FRED) | PDDL 1.0 |

## รายละเอียด

**S1 – Online Retail II (Chen, 2019)** ธุรกรรมทั้งหมดของร้านค้าปลีกออนไลน์ (ไม่มีหน้าร้าน) ที่จดทะเบียนในสหราชอาณาจักร ขายของขวัญ/ของตกแต่ง ลูกค้าจำนวนมากเป็นผู้ค้าส่ง
- ชีต `Year 2009-2010` 525,461 แถว (01/12/2009 – 09/12/2010) · ชีต `Year 2010-2011` 541,910 แถว (01/12/2010 – 09/12/2011) รวม 1,067,371 แถว (ตรงกับจำนวนที่ UCI ระบุ)
- คอลัมน์: Invoice, StockCode, Description, Quantity, InvoiceDate, Price (GBP), Customer ID, Country
- SHA-256: `bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980`

**S2 – World countries (mledoze/countries)** ข้อมูลประเทศ 250 รายการ: ชื่อ, ISO alpha-2/alpha-3, region, subregion, สกุลเงิน, เมืองหลวง, พื้นที่
- SHA-256: `a291e6fc38ff1f0dc847f2de226a26a4f841cb12f517d396300c7ec25fdc3f5d`

**S3 – Daily foreign exchange rates** อัตราแลกเปลี่ยนรายวัน 274,691 แถว (1971–ปัจจุบัน) คอลัมน์ Date, Country, Exchange rate = หน่วยเงินท้องถิ่นต่อ 1 USD (UK/Euro/Australia/NZ เป็นค่ากลับด้านจากต้นทาง) ค่าว่าง = วันที่ไม่มีการประกาศ
- SHA-256: `44f45ffad6b363032b29504bb22e49c6bd6eb3bd5c3cc64e1031afbb46bb2661`

## ข้อมูลที่กลุ่มสร้างขึ้นเอง (ไม่ใช่ข้อมูลจริง) — อยู่ใน `data/reference/`
| ไฟล์ | สร้างอย่างไร | ใช้ทำอะไร |
|---|---|---|
| `ref_country_mapping.csv` | กลุ่มเขียนเองด้วยมือ 10 แถว จากการเทียบชื่อประเทศใน S1 กับ S2 ที่จับคู่ไม่ได้ | แปลงชื่อประเทศ (EIRE→Ireland ฯลฯ) และแก้สกุลเงินในอดีต (Lithuania = LTL) |
| `ref_product_category_rules.csv` | กลุ่มเขียน regex คำสำคัญเอง 10 หมวด | จัดหมวดสินค้า (category) จากชื่อสินค้า — เป็นค่าที่ **อนุมานจากกฎ** ไม่ใช่หมวดจริงของบริษัท |

## การอ้างอิง (APA 7th)
- Chen, D. (2019). *Online Retail II* [Data set]. UCI Machine Learning Repository. https://doi.org/10.24432/C5CG6D
- Le Doze, M. (n.d.). *countries: World countries in JSON, CSV, XML and YAML* [Data set]. GitHub. https://github.com/mledoze/countries
- Board of Governors of the Federal Reserve System. (2026). *Foreign exchange rates – H.10* [Data set]. Retrieved December 17, 2026, from https://github.com/datasets/exchange-rates
