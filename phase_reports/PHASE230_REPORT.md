# Phase 2.3.0 — Full Prospect Ranking Report

**Generated from:** existing analysis and export CSVs only. No web scraping,
no paid APIs, no outreach, no new verification pipeline.

**Source inputs**
- `data/analysis/prospects_categorized.csv` — 2,263 businesses with existing
  classifications and individual opportunity scores.
- `data/analysis/opportunity_rankings.csv` — previous top-100 ranking (legacy
  individual opportunity scores reused verbatim for those businesses).
- `data/exports/all_local_businesses.csv` — complete business records (joined
  on `overture_gers_id`).
- `data/exports/contactable_businesses.csv` — contactable subset (2,238 of
  2,263 businesses).

**No source file was modified.**

## 1. Scoring formula

Each business receives four component scores on a 0–100 scale plus a separate
contactability score. The overall score is a weighted sum of the first three.

### overall_opportunity_score (0–100)

```
overall = 0.40 × commercial_attractiveness
        + 0.30 × service_fit
        + 0.30 × digital_presence_opportunity
```

Contactability is deliberately **excluded** from the overall score so that
contact availability alone cannot inflate commercial attractiveness. It is
reported as a separate field and used as a ranking tie-breaker and for
outreach prioritisation.

### commercial_attractiveness (0–100)

Reuses the existing factor points in `score_factors` from
`prospects_categorized.csv`, excluding the contact-related factor:

```
base = commercial_relevance + locality_assignment + overture_confidence
       + service_relevance            (existing factor points; max 65)
commercial_attractiveness = base / 65 × 100
```

- `commercial_relevance` (max 25): prospect-class commercial value
  (e.g. Potential commercial businesses 25; Professional services 22;
  Other or uncertain 10).
- `locality_assignment` (max 15): strong 15 / approximate 10.
- `overture_confidence` (max 15): high 15 / medium 10 / low 5 / very_low 2.
- `service_relevance` (max 10): number of relevant digital-service hypotheses.

**Excluded:** `contact_methods` (max 20) — phone/email/social availability,
to satisfy the requirement that contact availability not inflate commercial
attractiveness. **Also excluded:** `website_condition` — belongs to digital
presence below.

### digital_presence_opportunity (0–100)

Digital-presence gaps observable from source data:

| Signal | Points |
|---|---|
| No website listed in source record (`has_website_field == 0`) | 50 |
| Website listed but not checked | 16.7 (5/15 × 50) |
| Social-only presence (`social_only == 1`) | +20 |
| No email listed | +20 |
| No social profile listed | +10 |
| Cap | 100 |

**Important:** "No website listed" means no website appears in the source
(Overture) record. It is not a verified absence — `website_checked` is false
for every record, so a business without a listed website may still have a
website. This is scored as an *opportunity*, not a confirmed fact.

### service_fit (0–100)

Based on individual digital-service opportunity scores (raw 0–200 scale,
then ÷ 2):

```
service_fit = min(service_score_total, 200) / 200 × 100
```

Per-service score = relevance points + observed-gap points:

- **Relevance points** (when `op_*_relevant == yes`):
  confidence high = 10, medium = 6, low = 3; when `relevant == no`: 1
  (residual category-level hypothesis).
- **Observed-gap points** (when relevant == yes and the observed basis
  documents an identified gap): website development 50; WhatsApp 25;
  digital prescriptions & clinic workflows 30; inventory / order management
  20; digital forms & paperless workflows 15; business management software
  15; online appointment booking 10; customer relationship management 10;
  basic automation & AI integration 5.

**Legacy reuse:** the 100 businesses in `opportunity_rankings.csv` keep their
existing individual `op_*_score` values for the seven services scored by the
legacy ranking (website development, online appointment booking, WhatsApp
integration, business management software, inventory / order management,
digital prescriptions & clinic workflows, basic automation & AI integration),
plus `total_opportunity_score`, unchanged — they are not recalculated. The two
services not scored by the legacy ranking (digital forms & paperless workflows;
customer relationship management) are scored for them with the same
category-rule mapping used elsewhere. This is why some legacy businesses show
service-fit scores driven by e.g. digital prescriptions (a category-rule score
carried forward from the previous phase).

### contactability (0–100, separate field)

Listed contact channels only: phone 45 + email 35 + social 20. Used as a
ranking tie-breaker (after overall score) and for outreach prioritisation;
never mixed into commercial attractiveness.

## 2. Ranking and priority classes

Businesses are sorted by: overall score (desc), contactability (desc),
commercial attractiveness (desc), service fit (desc), digital presence
opportunity (desc), name (asc), source_record_id (asc) — a fully deterministic
order. `overall_rank` is continuous from 1 to 2,263.

| Priority class | Threshold | Count |
|---|---|---|
| A | overall_opportunity_score ≥ 75 | 616 |
| B | 55 ≤ overall_opportunity_score < 75 | 1010 |
| C | overall_opportunity_score < 55 | 637 |

## 3. Recommended services

`primary_recommended_service` is the highest-scoring digital service for the
business (legacy scores for the previous top-100; category-rule scores for the
rest), with ties broken by service priority order
(website development → appointment booking → WhatsApp → … → basic automation &
AI integration). `secondary_recommended_service` is the runner-up. Businesses
with no relevant service hypothesis are blank.

## 4. Evidence level

| Level | Rule |
|---|---|
| high | classification confidence high AND Overture confidence ≥ 0.7 AND at least one observed digital-services gap |
| low | classification confidence low OR prospect class "Other or uncertain" OR Overture confidence < 0.4 |
| medium | otherwise |

## 5. Validation results

- Exactly 2,263 unique business records (`overture_gers_id` / `source_record_id`).
- No missing or duplicated business IDs.
- Every record has an overall score (0–100) and a unique, continuous rank
  1–2,263.
- All 100 businesses from the previous `opportunity_rankings.csv` remain
  identifiable via `in_previous_top100 = Yes` and `previous_top100_rank`.
- Original database, source CSVs and previous rankings were not modified.

## 6. Top 100 — locality distribution

locality
Aundh              43
Pimple Saudagar    30
Pimple Gurav       13
Sangvi              9
Dapodi              5

## 7. Top 100 — business-category distribution

project_category
Unmapped                      58
Clothing stores               13
Restaurants and cafes          7
Electronics shops              5
Salons and beauty parlours     4
Real estate agencies           4
Grocery stores                 3
Professional services          2
Hardware stores                2
Gyms                           2

## 8. Most common recommended services (top 100)

primary_recommended_service
Website development    100

## 9. Comparison with previous top 100

- Previous top-100 businesses retained in new top 100: 4/100
- New entrants: 96
- Dropped out: 96

### Businesses that dropped out of the top 100

 previous_rank                                                                                   name           project_category     locality total_opportunity_score
             1                                                               Zunzunwala dental clinic                   Unmapped Pimple Gurav                   191.6
             4                                                                         Eleconsolution          Electronics shops       Dapodi                   176.2
             5                                                                         BAYA Computers          Electronics shops Pimple Gurav                   166.2
             6                                                                     Durga Nashta House                   Unmapped       Dapodi                   155.3
             7                                                           Sunita Ladies Beauty Parlour Salons and beauty parlours Pimple Gurav                   153.7
             9                                                               Golden Steel Corporation                   Unmapped Pimple Gurav                   153.7
            10                                                Anucool Industrial Aids Private Limited                   Unmapped Pimple Gurav                   153.7
            11                                                              Jyoti English High School                   Unmapped Pimple Gurav                   147.5
            12                                                          Surya Fire Safety Enterprises                   Unmapped Pimple Gurav                   146.6
            13                                    Pradhanmantri Bharatiya Jan Aushadhi Kendra Bhosari                   Unmapped       Dapodi                   146.6
            14                                                                            Singh Kebab                   Unmapped Pimple Gurav                   145.3
            15                                                           Waghole Engineering Projects                   Unmapped Pimple Gurav                   143.7
            16                                                                        Kromatech Tools                   Unmapped Pimple Gurav                   143.7
            17                                                                      Advance Precitech                   Unmapped Pimple Gurav                   143.7
            18                                                                           Rohan Motors                   Unmapped Pimple Gurav                   142.1
            19                                                                   Morris Garages India                   Unmapped Pimple Gurav                   142.1
            20                                                                         Utech Computer                   Unmapped Pimple Gurav                   136.7
            21                                                                              SA Motors      Professional services Pimple Gurav                   136.7
            22                                                                           Axis Proxima                   Unmapped Pimple Gurav                   136.7
            24                                                              Neelkamal Precision Works                   Unmapped Pimple Gurav                   133.7
            25                                                                             HPCL Plant                   Unmapped Pimple Gurav                   133.7
            26                                                                     Brihans Industries                   Unmapped Pimple Gurav                   133.7
            27                                                                       Yash Enterprises                   Unmapped Pimple Gurav                   128.7
            28                                                                         Wisdom Edutech                   Unmapped Pimple Gurav                   127.5
            29                                                          Nehru Nagar Jyoti High School                   Unmapped Pimple Gurav                   127.5
            30                                                              Bharati Box Manufacturing                   Unmapped Pimple Gurav                   122.7
            31                                                         Anna Saheb Magar Swimming Pool                   Unmapped Pimple Gurav                   122.7
            32                                                                               Duroflex                   Unmapped Pimple Gurav                   116.2
            33                                                                     Jayshree Jewellers                   Unmapped       Dapodi                   112.7
            34                                                                   Ghanshyam Enterprise                   Unmapped Pimple Gurav                   112.7
            35                                                                         Yashwant Nagar                   Unmapped Pimple Gurav                   108.0
            36                                                                         Mayur Panorama                   Unmapped Pimple Gurav                   108.0
            37                                                                                Robu.in          Electronics shops Pimple Gurav                   106.2
            38                                                     TERI Project Office, MCCIA bhosari                   Unmapped Pimple Gurav                   102.7
            39                                                    Yog Electro Process Private Limited                   Unmapped Pimple Gurav                    98.7
            40                                                   Tuffcraft Limpet Works OPC PVT. LTD.                   Unmapped Pimple Gurav                    98.7
            41                                                                      Spark Enterprises                   Unmapped Pimple Gurav                    98.7
            42                                                                  Rooplaxmi Electricals                   Unmapped       Dapodi                    98.7
            43                                                                      Rishab Industries                   Unmapped Pimple Gurav                    98.7
            44                                                        Raj Gauri Engineering Pvt. Ltd.                   Unmapped Pimple Gurav                    98.7
            45                                                                           PSR Toolings                   Unmapped Pimple Gurav                    98.7
            46                                                           Arora Refractories Pvt. Ltd.                   Unmapped Pimple Gurav                    98.7
            47                                                             Shree Kuber Ganpati Mandir                   Unmapped Pimple Gurav                    95.8
            48                                                                     Shree Datta Mandir                   Unmapped Pimple Gurav                    95.8
            49                                                                    Amba Bhavani Temple                   Unmapped       Dapodi                    95.8
            50                    Townhouse OAK Rudra Residency Near Sant Tukaram Nagar Metro Station                   Unmapped Pimple Gurav                    95.3
            51                                   FabHotel Rudra Residency - Hotel in Pimpri-Chinchwad                   Unmapped Pimple Gurav                    95.3
            52                                            FabHotel Pancharatna Regency - Hotel , Pune                   Unmapped Pimple Gurav                    95.3
            53                                                                Prostick Adhesive Tapes                   Unmapped Pimple Gurav                    93.7
            54                                                                        Onyx Technology                   Unmapped Pimple Gurav                    93.7
            55 M/s Smith International - Cutting Tools, Hand Tools and Abrasives Dealer and Suppliers                   Unmapped Pimple Gurav                    93.7
            56                                                                    Innovative Solution                   Unmapped Pimple Gurav                    93.7
            57                                                Gurunanak Transmissions Private Limited                   Unmapped Pimple Gurav                    93.7
            58                                                     Elscint Automation Private Limited                   Unmapped Pimple Gurav                    93.7
            59                                                                  Crown Rubber Products                   Unmapped Pimple Gurav                    93.7
            60                                                                 Busch Vacuum Solutions                   Unmapped Pimple Gurav                    93.7
            61                                                                             Abra Sales                   Unmapped Pimple Gurav                    93.7
            62                                                           Zeus Numerix Private Limited      Professional services       Dapodi                    91.7
            63                                                                        S Mahipal Steel      Professional services Pimple Gurav                    91.7
            64                                                                   Phoenix Microsystems                   Unmapped Pimple Gurav                    91.7
            65                                                                  Indian Laser Technik       Professional services Pimple Gurav                    91.7
            66                                                           Math Tuition Classes Cuemath                   Unmapped Pimple Gurav                    87.5
            67  Engineering Cluster Pune (SPV) Sukhakarta General Engineering Cluster Private Limited                   Unmapped Pimple Gurav                    87.5
            68                                                                         Sharayu Toyota                   Unmapped Pimple Gurav                    87.1
            69                                                                     Pune Polymer House      Professional services Pimple Gurav                    86.7
            70                                         NDT Metal Solutions Laboratory Private Limited                   Unmapped Pimple Gurav                    86.7
            71                                                                 Home Cleaning Services      Professional services Pimple Gurav                    86.7
            72                                                        Sahas Auto Components Pvt. Ltd.                   Unmapped Pimple Gurav                    82.1
            73                                                                               MG Motor                   Unmapped Pimple Gurav                    82.1
            74                                                     JK Tyre Steel Wheels, Balaji Tyres                   Unmapped       Dapodi                    82.1
            75                                                            Apollo Tyres - Balaji Tyres                   Unmapped       Dapodi                    82.1
            76                                                                     Aakash Consultants                   Unmapped Pimple Gurav                    79.2
            77                                                                State Bank Of India ATM                   Unmapped Pimple Gurav                    74.2
            78                                                             Punjab National Bank - CDM                   Unmapped Pimple Gurav                    74.2
            79                                                                   Punjab National Bank                   Unmapped Pimple Gurav                    74.2
            80                                          HDFC ERGO Insurance Agent: Shaikh Abrar Miras                   Unmapped Pimple Gurav                    74.2
            81                                                                          Axis Bank ATM                   Unmapped Pimple Gurav                    74.2
            82                                                                              Axis Bank                   Unmapped       Dapodi                    74.2
            83                                                                              Axis Bank                   Unmapped Pimple Gurav                    74.2
            84                                                                        Anmol Adhesives      Professional services Pimple Gurav                    71.7
            85                                                     Rays Pune - Metallurgy & Metrology                   Unmapped Pimple Gurav                    67.7
            86                                                             Innovative Solutions India                   Unmapped Pimple Gurav                    67.7
            87                                                                      Imperial Auctions                   Unmapped Pimple Gurav                    67.7
            88                                                                     Elscint Automation                   Unmapped Pimple Gurav                    67.7
            89                                                                  Chemitech Enterprises                   Unmapped Pimple Gurav                    67.7
            90                                                     Brahma Kumaris, Mukund Nagar, Pune                   Unmapped Pimple Gurav                    67.7
            91                                                                              Zbotic.in                   Unmapped Pimple Gurav                    62.7
            92                           Yokohama Club Network - Chandrika Enterprises, Pimpri Colony                   Unmapped Pimple Gurav                    62.7
            93                                                                Treebo Riwaayat Regency                   Unmapped Pimple Gurav                    62.7
            94                                                                Sehgal Wheels Pvt. Ltd.                   Unmapped Pimple Gurav                    62.7
            95                                                           Moxie Supply Private Limited                   Unmapped Pimple Gurav                    62.7
            96                                                                    Kuber Auto Pressing                   Unmapped       Dapodi                    62.7
            97                                                Hindustan Petroleum Corporation Limited                   Unmapped Pimple Gurav                    62.7
            98                                                         Baba Govindram Jhulelal Mandir                   Unmapped Pimple Gurav                    55.8
            99                                                                             ICICI Bank                   Unmapped Pimple Gurav                    54.2
           100                                                      Irrigation Research Division Pune                   Unmapped Pimple Gurav                    37.2

### New entrants to the top 100

 overall_rank                                                     name           project_category                  prospect_class        locality  overall_opportunity_score primary_recommended_service
            1     HP World Khodape Enterprises Laptop Sales & Services          Electronics shops             Retail and shopping           Aundh                      93.25         Website development
            2                                 Go Fashion India Limited            Clothing stores             Retail and shopping           Aundh                      90.17         Website development
            3                                         AP Maths Academy      Professional services           Professional services           Aundh                      87.95         Website development
            4                                Anand Trading Corporation                   Unmapped           Professional services          Sangvi                      87.95         Website development
            5                                    House Of Bumble Salon Salons and beauty parlours Potential commercial businesses           Aundh                      87.55         Website development
            6                                 Shree Sai Printing Press                   Unmapped Potential commercial businesses           Aundh                      87.55         Website development
            8                                           V Shoe Palace.            Clothing stores             Retail and shopping Pimple Saudagar                      87.17         Website development
            9                                                    Enaya            Clothing stores             Retail and shopping           Aundh                      87.10         Website development
           10                                 Go Fashion India Limited            Clothing stores             Retail and shopping Pimple Saudagar                      87.10         Website development
           11                                       Lucky Scrap Centre            Clothing stores             Retail and shopping    Pimple Gurav                      87.10         Website development
           12       PUSHPANJALI - Best Wholesale Saree Shop in Pimpri.            Clothing stores             Retail and shopping Pimple Saudagar                      87.10         Website development
           13                                        La Commercia Pune       Real estate agencies           Professional services           Aundh                      86.45         Website development
           14                            Bajirao Gayakwad Udyog Bhawan                   Unmapped Potential commercial businesses           Aundh                      85.97         Website development
           15                                          Barbeque Nation                   Unmapped            Food and hospitality           Aundh                      85.70         Website development
           16                                          Indie Fine Dine                   Unmapped            Food and hospitality           Aundh                      85.70         Website development
           17                               Ishanya Restaurant and Bar      Restaurants and cafes            Food and hospitality          Dapodi                      85.70         Website development
           18                                 Rahul Restaurant and Bar                   Unmapped            Food and hospitality           Aundh                      85.70         Website development
           19                                          Ghar Kaa Khaana      Restaurants and cafes            Food and hospitality           Aundh                      85.63         Website development
           20                               Kareems Westend Mall Aundh      Restaurants and cafes            Food and hospitality           Aundh                      85.63         Website development
           21                           Barbozaaa, Westend Mall, Aundh                   Unmapped             Retail and shopping           Aundh                      85.60         Website development
           22                                        Jayhanuman Market             Grocery stores             Retail and shopping           Aundh                      85.60         Website development
           23                                             Naresh Wines                   Unmapped             Retail and shopping Pimple Saudagar                      85.60         Website development
           24                                           Prem Furniture                   Unmapped             Retail and shopping           Aundh                      85.60         Website development
           25                                      Vilas Communication          Electronics shops             Retail and shopping          Sangvi                      85.60         Website development
           26                           Westend Center One, Aundh Pune                   Unmapped             Retail and shopping           Aundh                      85.60         Website development
           28                                              Atlas copco      Professional services           Professional services          Sangvi                      84.88         Website development
           29                     Ankura Hospital for women & Children                   Unmapped            Healthcare providers           Aundh                      84.85         Website development
           30                      Aundh Institute of Medical Sciences                   Unmapped            Healthcare providers           Aundh                      84.77         Website development
           31                                            Convergys BPO                   Unmapped Potential commercial businesses           Aundh                      84.47         Website development
           32                                      SMD Gearbox Pvt Ltd                   Unmapped Potential commercial businesses Pimple Saudagar                      84.47         Website development
           33                                                  Siemens                   Unmapped Potential commercial businesses           Aundh                      84.47         Website development
           34                                     Studio11 Salon & Spa Salons and beauty parlours Potential commercial businesses Pimple Saudagar                      84.47         Website development
           35                                Tata Consultancy Services                   Unmapped Potential commercial businesses          Dapodi                      84.47         Website development
           36                            Thermax Ltd Chemical Division                   Unmapped Potential commercial businesses    Pimple Gurav                      84.47         Website development
           37                                        Varad Salon, Pune Salons and beauty parlours Potential commercial businesses           Aundh                      84.47         Website development
           38                                     Anil M Bhosle Clinic                   Unmapped            Healthcare providers           Aundh                      84.32         Website development
           39                          Shree Sadguru Homeopathy Clinic                   Unmapped            Healthcare providers           Aundh                      84.32         Website development
           40                                           Titan Eye Plus                   Unmapped            Healthcare providers           Aundh                      84.32         Website development
           41                                               Midc Chowk      Restaurants and cafes            Food and hospitality          Dapodi                      84.13         Website development
           42                                               Abra Sales            Hardware stores             Retail and shopping          Dapodi                      84.10         Website development
           43                                              Allen Solly                   Unmapped             Retail and shopping           Aundh                      84.10         Website development
           44                                     Ankita communication          Electronics shops             Retail and shopping           Aundh                      84.10         Website development
           45                                           Baba Mens Wear                   Unmapped             Retail and shopping Pimple Saudagar                      84.10         Website development
           46                                          Champion Sports                   Unmapped             Retail and shopping           Aundh                      84.10         Website development
           47                                         DripInk clothing            Clothing stores             Retail and shopping Pimple Saudagar                      84.10         Website development
           48                                                Go Colors                   Unmapped             Retail and shopping           Aundh                      84.10         Website development
           49                                      Hari Om Electricals                   Unmapped             Retail and shopping Pimple Saudagar                      84.10         Website development
           50                                         Jaybee Hardwares            Hardware stores             Retail and shopping    Pimple Gurav                      84.10         Website development
           51                                          Kerala Pet Shop                   Unmapped             Retail and shopping Pimple Saudagar                      84.10         Website development
           52                                          Kunal Wine Mart                   Unmapped             Retail and shopping    Pimple Gurav                      84.10         Website development
           53                                      Neelkamal Jewellers            Clothing stores             Retail and shopping Pimple Saudagar                      84.10         Website development
           54                                      Oneness Electronics          Electronics shops             Retail and shopping Pimple Saudagar                      84.10         Website development
           55                                        Parihar Furniture                   Unmapped             Retail and shopping           Aundh                      84.10         Website development
           56                 Puna Trading Company and Steel Furniture                   Unmapped             Retail and shopping    Pimple Gurav                      84.10         Website development
           57                        Punekar Eye Care And Contact Lens            Clothing stores             Retail and shopping           Aundh                      84.10         Website development
           58                                       Raj Communications                   Unmapped             Retail and shopping Pimple Saudagar                      84.10         Website development
           59                                             Royal Sports            Clothing stores             Retail and shopping    Pimple Gurav                      84.10         Website development
           60                                       The Gangster Store            Clothing stores             Retail and shopping Pimple Saudagar                      84.10         Website development
           61                                              Tuan Jewels            Clothing stores             Retail and shopping           Aundh                      84.10         Website development
           62                                       Vision City Optics            Clothing stores             Retail and shopping           Aundh                      84.10         Website development
           65                                              Cost 2 Cost                   Unmapped             Retail and shopping Pimple Saudagar                      83.75         Website development
           66                                           Delhi Junction                   Unmapped             Retail and shopping Pimple Saudagar                      83.75         Website development
           67                                 Dil Ka Bhai Mens Parlour                   Unmapped             Retail and shopping Pimple Saudagar                      83.75         Website development
           68                                                 Eternity                   Unmapped             Retail and shopping          Sangvi                      83.75         Website development
           69                                              Jai Ganesha                   Unmapped             Retail and shopping    Pimple Gurav                      83.75         Website development
           70                                                Jobs Pune             Grocery stores             Retail and shopping           Aundh                      83.75         Website development
           71                                         Nitin Cyber Zone                   Unmapped             Retail and shopping Pimple Saudagar                      83.75         Website development
           72                                         Priya Collection                   Unmapped             Retail and shopping Pimple Saudagar                      83.75         Website development
           73                                                 Sai Saga                   Unmapped             Retail and shopping Pimple Saudagar                      83.75         Website development
           74                                     Shivam Communication                   Unmapped             Retail and shopping Pimple Saudagar                      83.75         Website development
           75                                  Shraddha General Stores             Grocery stores             Retail and shopping          Sangvi                      83.75         Website development
           76                                     Sun Lite Electronics                   Unmapped             Retail and shopping Pimple Saudagar                      83.75         Website development
           77                                         Vijay Flour Mill                   Unmapped             Retail and shopping          Sangvi                      83.75         Website development
           78                                  Zeal- Fashion redefined                   Unmapped             Retail and shopping           Aundh                      83.75         Website development
           79                                              Harsh Vihar       Real estate agencies           Professional services           Aundh                      83.38         Website development
           80                                    Kohinoor World Towers       Real estate agencies           Professional services Pimple Saudagar                      83.38         Website development
           81                                                 Shivdham       Real estate agencies           Professional services           Aundh                      83.38         Website development
           82                                          House Of Bumble Salons and beauty parlours Potential commercial businesses           Aundh                      82.97         Website development
           83                                       Aundh Kusti Kendra                       Gyms Potential commercial businesses           Aundh                      82.90         Website development
           84                                          B T Adwani Hall                   Unmapped Potential commercial businesses Pimple Saudagar                      82.90         Website development
           85                                            Bhatia Sports                       Gyms Potential commercial businesses Pimple Saudagar                      82.90         Website development
           86                                   Bremen Business Centre                   Unmapped Potential commercial businesses           Aundh                      82.90         Website development
           87                                        Chicago Pneumatic                   Unmapped Potential commercial businesses          Sangvi                      82.90         Website development
           88 Controllerate of Quality Assurance Engineering Equipment                   Unmapped Potential commercial businesses           Aundh                      82.90         Website development
           89                                         Om Sai Engineers                   Unmapped Potential commercial businesses    Pimple Gurav                      82.90         Website development
           90                                      Rajdeep Enterprises                   Unmapped Potential commercial businesses Pimple Saudagar                      82.90         Website development
           91                                       TATA Toyo Radiator                   Unmapped Potential commercial businesses    Pimple Gurav                      82.90         Website development
           92                                       Uttam Gavla Steels                   Unmapped Potential commercial businesses          Sangvi                      82.90         Website development
           93                                         Zain Corporation                   Unmapped Potential commercial businesses          Dapodi                      82.90         Website development
           94                                       Atithi Misal House      Restaurants and cafes            Food and hospitality Pimple Saudagar                      82.63         Website development
           95                                          Barbeque Nation                   Unmapped            Food and hospitality           Aundh                      82.63         Website development
           96                                Bombay Sandwich and Pizza      Restaurants and cafes            Food and hospitality Pimple Saudagar                      82.63         Website development
           97                      Hotel Chhatrapati Family Restaurant      Restaurants and cafes            Food and hospitality           Aundh                      82.63         Website development
           98                                     Hotel Karachi Bhavan                   Unmapped            Food and hospitality Pimple Saudagar                      82.63         Website development
           99                                             Hotel Vrunda                   Unmapped            Food and hospitality          Sangvi                      82.63         Website development
          100                                       Malashree Pure Veg                   Unmapped            Food and hospitality Pimple Saudagar                      82.63         Website development

### Major ranking changes explained

The previous ranking was driven by `total_opportunity_score`, a sum of
individual digital-service opportunity scores (raw scale ~0–190). That
favoured businesses with many category-rule service hypotheses — notably
healthcare clinics (digital prescriptions worth up to 51 points) and
electronics retailers — regardless of website presence.

The new overall score weights commercial attractiveness (40%), service fit
(30%) and digital-presence opportunity (30%), with contact-method points
removed from commercial attractiveness. Consequences:

- Clinics and retailers that already have a listed website lose the
  "no website listed" digital-presence boost and tend to drop out unless
  their commercial class and service mix remain strong.
- Website-less businesses in high-value classes (healthcare, professional
  services, financial services, potential commercial) rise because the
  website-development gap now contributes up to 50 points of digital
  presence plus the service-fit weight of website development.
- Businesses with strong listings (phone + email + social) keep an advantage
  through the separate contactability field and the contactability tie-break,
  but contact availability alone no longer inflates the commercial score.
- All 100 businesses in the new top 100 have "Website development" as their
  primary recommended service: every one lacks a listed website in the source
  record, so website development is both their largest digital-presence gap
  (up to 50 points) and their leading service-fit contributor. Their
  secondary recommendations vary (WhatsApp integration, inventory / order
  management, digital prescriptions, digital forms).

## 10. Data limitations

- Website presence is **not verified**: `website_checked` is false for all
  records. A missing website field means "no website listed in the source
  record", not "confirmed no website".
- Individual service scores for the 2,163 businesses outside the previous
  top-100 are category-rule estimates from `prospects_categorized.csv`, not
  observed needs.
- Overture confidence varies (very_low to high); low-confidence records are
  flagged as evidence level low/medium.
- Contactability reflects listed fields only; it is not verified reachability.
- 25 businesses have no usable contact listed (`no_usable_contact == 1`) and
  are outside the contactable subset.
- Legacy top-100 individual scores were carried forward unchanged, including
  any category-rule assumptions from the previous phase.

## Deliverables

- `phase_reports/full_prospect_rankings.csv` — all 2,263 ranked businesses
  (original columns preserved, new ranking columns appended).
- `phase_reports/full_prospect_top100.csv` — top 100 of the new ranking.
- `phase_reports/full_prospect_rankings_summary.csv` — score, priority,
  locality, category and service distributions plus previous top-100
  comparison.
- `phase_reports/PHASE230_REPORT.md` — this report.
