## Verified hub registry

| Hub | County (Census) | FIPS | State | Census region / division | IANA timezone | FEMA county type | Proposed FIPS match |
|---|---|---|---|---|---|---|---|
| Chicago, IL | Cook County (LSAD 06) | `17031` | IL | Midwest / East North Central | America/Chicago | County | yes |
| Minneapolis, MN | Hennepin County (LSAD 06) | `27053` | MN | Midwest / West North Central | America/Chicago | County | yes |
| Detroit, MI | Wayne County (LSAD 06) | `26163` | MI | Midwest / East North Central | America/Detroit | County | yes |
| St. Louis, MO | St. Louis city (LSAD 25) | `29510` | MO | Midwest / West North Central | America/Chicago | City | yes |
| Denver, CO | Denver County (LSAD 06) | `08031` | CO | West / Mountain | America/Denver | County | yes |
| Dallas, TX | Dallas County (LSAD 06) | `48113` | TX | South / West South Central | America/Chicago | County | yes |
| Houston, TX | Harris County (LSAD 06) | `48201` | TX | South / West South Central | America/Chicago | County | yes |
| Miami, FL | Miami-Dade County (LSAD 06) | `12086` | FL | South / South Atlantic | America/New_York | County | yes |

## A. Full hub profiles: building ALRB in % of county building value per year (NRI v1.20.0, December 2025)

`N/A` = FEMA 'Not Applicable' (null in API), counted as 0 in the aggregates. `0` = FEMA 'No Expected Annual Losses' (a real zero).

| Hub | WNTW | CWAV | ISTM | IFLD | CFLD | HRCN | TRND | HAIL | SWND | HWAV | Aggregate (10) | Dominant | Completeness |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| Chicago, IL | 0.00012 | 0.00000 | 0.00015 | 0.10889 | 0.00000 | 0.00001 | 0.01150 | 0.00108 | 0.00016 | 0.00000 | **0.1219** | IFLD (89%) | complete |
| Minneapolis, MN | 0.00013 | 0.00000 | 0.00012 | 0.06304 | N/A | N/A | 0.01338 | 0.01038 | 0.00230 | 0.00000 | **0.0894** | IFLD (71%) | complete |
| Detroit, MI | 0.00013 | 0.00000 | 0.00059 | 0.06642 | 0.00002 | 0.00003 | 0.00581 | 0.00003 | 0.00188 | 0.00000 | **0.0749** | IFLD (89%) | complete |
| St. Louis, MO | 0.00007 | 0.00000 | 0.00046 | 0.12216 | N/A | 0.00002 | 0.01602 | 0.00145 | 0.00168 | 0.00000 | **0.1419** | IFLD (86%) | complete |
| Denver, CO | 0.00011 | 0.00006 | 0.00000 | 0.06882 | N/A | N/A | 0.01390 | 0.05176 | 0.00089 | 0.00000 | **0.1355** | IFLD (51%) | complete |
| Dallas, TX | 0.00005 | 0.00006 | 0.00058 | 0.07251 | N/A | 0.00014 | 0.01970 | 0.02922 | 0.00033 | 0.00000 | **0.1226** | IFLD (59%) | complete |
| Houston, TX | 0.00001 | 0.00008 | 0.00042 | 0.12955 | 0.00026 | 0.05103 | 0.00750 | 0.00018 | 0.00045 | 0.00000 | **0.1895** | IFLD (68%) | complete |
| Miami, FL | 0.00000 | 0.00017 | N/A | 0.07491 | 0.00508 | 0.08069 | 0.00212 | 0.00071 | 0.00002 | 0.00000 | **0.1637** | HRCN (49%) | complete |

### Category aggregates (% per year)

| Hub | Winter | Flood | Hurricane | Severe Storm | Heat |
|---|---:|---:|---:|---:|---:|
| Chicago, IL | 0.000269 | 0.10889 | 0.00001 | 0.01274 | 0.00000210 |
| Minneapolis, MN | 0.000257 | 0.06304 | 0.00000 | 0.02605 | 0.00000033 |
| Detroit, MI | 0.000721 | 0.06644 | 0.00003 | 0.00772 | 0.00000021 |
| St. Louis, MO | 0.000534 | 0.12216 | 0.00002 | 0.01915 | 0.00000075 |
| Denver, CO | 0.000173 | 0.06882 | 0.00000 | 0.06655 | 0.00000019 |
| Dallas, TX | 0.000695 | 0.07251 | 0.00014 | 0.04926 | 0.00000036 |
| Houston, TX | 0.000501 | 0.12981 | 0.05103 | 0.00814 | 0.00000028 |
| Miami, FL | 0.000173 | 0.07999 | 0.08069 | 0.00286 | 0.00000011 |

### Overall ranking (10-hazard aggregate ALRB)

| Rank | Hub | Aggregate %/yr | Dominant hazard | Inland Flooding share | Rank if IFLD excluded (diagnostic) |
|---:|---|---:|---|---:|---:|
| 1 | houston | 0.1895 | IFLD | 68% | 3 |
| 2 | miami | 0.1637 | HRCN | 46% | 1 |
| 3 | st_louis | 0.1419 | IFLD | 86% | 6 |
| 4 | denver | 0.1355 | IFLD | 51% | 2 |
| 5 | dallas | 0.1226 | IFLD | 59% | 4 |
| 6 | chicago | 0.1219 | IFLD | 89% | 7 |
| 7 | minneapolis | 0.0894 | IFLD | 71% | 5 |
| 8 | detroit | 0.0749 | IFLD | 89% | 8 |

## B. Midwest winter ranking (WNTW + CWAV + ISTM)

| Rank | Hub | Winter ALRB %/yr | Winter EAL (building, USD/yr) | WNTW ALRB % (share) | CWAV ALRB % (share) | ISTM ALRB % (share) | WNTW freq (events/yr) | CWAV freq (event-days/yr) | ISTM freq (event-days/yr) |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | detroit | 0.000721 | 2,570,811 | 0.000128 (18%) | 0.000001 (0%) | 0.000593 (82%) | 10.21 | 2.68 | 1.88 |
| 2 | st_louis | 0.000534 | 396,637 | 0.000069 (13%) | 0.000000 (0%) | 0.000464 (87%) | 8.74 | 1.68 | 1.55 |
| 3 | chicago | 0.000269 | 2,698,204 | 0.000116 (43%) | 0.000000 (0%) | 0.000153 (57%) | 14.60 | 4.25 | 0.58 |
| 4 | minneapolis | 0.000257 | 768,676 | 0.000132 (51%) | 0.000001 (0%) | 0.000125 (48%) | 16.58 | 8.95 | 0.49 |

Alternative orderings (context only): by_winter_EALB_usd: chicago > detroit > minneapolis > st_louis; by_WNTW_AFREQ_events_per_year: minneapolis > chicago > detroit > st_louis; by_CWAV_AFREQ_event_days_per_year: minneapolis > chicago > detroit > st_louis; by_WNTW_RISKS: chicago > minneapolis > detroit > st_louis

## C. Miami-Dade vs Harris (Houston)

| Hazard | Metric | Miami-Dade | Harris |
|---|---|---:|---:|
| Hurricane | ALRB %/yr | 0.08069 | 0.05103 |
| | EAL building (USD/yr) | 289,479,224 | 428,046,822 |
| | Exposure EXPB (USD) / share of county building value | 358,729,132,902 / 100.0% | 838,732,368,396 / 100.0% |
| | Annualized frequency (events/year) | 0.305 | 0.1836 |
| | Historic loss ratio HLRB | 0.002783 | 0.002783 |
| | ALR national percentile | 85.3 | 83.8 |
| Inland Flooding | ALRB %/yr | 0.07491 | 0.12955 |
| | EAL building (USD/yr) | 268,717,820 | 1,086,745,610 |
| | Exposure EXPB (USD) / share of county building value | 358,306,228,571 / 99.9% | 838,543,904,795 / 100.0% |
| | Annualized frequency (event-days/year (documented for v1.19 'Riverine Flooding')) | 4 | 5.143 |
| | Historic loss ratio HLRB | 0.0001875 | 0.000252 |
| | ALR national percentile | 49.7 | 85.5 |
| Coastal Flooding | ALRB %/yr | 0.00508 | 0.00026 |
| | EAL building (USD/yr) | 18,240,801 | 2,156,974 |
| | Exposure EXPB (USD) / share of county building value | 181,093,679,480 / 50.5% | 197,921,460,022 / 23.6% |
| | Annualized frequency (events/year) | 2.25 | 3.761 |
| | Historic loss ratio HLRB | 0.003426 | 0.003426 |
| | ALR national percentile | 68.2 | 48.3 |

## D. Dallas County breakdown

Overall rank among the 8 hubs: **5 of 8**. Composite (all-18-hazard) ALR national percentile: 29.5.

| Hazard | ALRB %/yr | Share of Dallas aggregate | Rank among 8 hubs | National ALR percentile | FEMA EAL rating |
|---|---:|---:|---:|---:|---|
| IFLD | 0.072507 | 59.14% | 5 | 38.6 | Very High |
| HAIL | 0.029224 | 23.84% | 2 | 98.3 | Very High |
| TRND | 0.019700 | 16.07% | 1 | 97.9 | Very High |
| ISTM | 0.000578 | 0.47% | 2 | 38.8 | Very High |
| SWND | 0.000332 | 0.27% | 6 | 15.5 | Relatively High |
| HRCN | 0.000144 | 0.12% | 3 | 28.9 | Relatively Low |
| CWAV | 0.000063 | 0.05% | 3 | 21.0 | Very High |
| WNTW | 0.000054 | 0.04% | 6 | 27.2 | Very High |
| HWAV | 0.000000 | 0.00% | 3 | 5.1 | Very High |
| CFLD | N/A |  | - | - | Not Applicable |

Dallas category ranks among 8: Winter 2, Flood 5, Hurricane 3, Severe Storm 2, Heat 3

## Historical weather 2025 (ERA5 via Open-Meteo, modelled grid cell)

| Hub | Grid cell (lat, lon, elev m) | Days | Nulls | Snow days >0 | Total snow cm | Days Tmin<0°C | Precip mm | Max daily gust km/h (date) |
|---|---|---:|---:|---:|---:|---:|---:|---|
| chicago | 42.0, -87.75, 241 | 365 | 0 | 45 | 68.7 | 104 | 881.3 | 85.3 (2025-11-26) |
| minneapolis | 45.0, -93.25, 253 | 365 | 0 | 52 | 79.2 | 134 | 839.4 | 73.4 (2025-02-06) |
| detroit | 42.25, -83.0, 182 | 365 | 0 | 48 | 71.8 | 113 | 815.1 | 81.4 (2025-04-03) |
| st_louis | 38.75, -90.25, 145 | 365 | 0 | 19 | 50.4 | 82 | 1087.6 | 86.4 (2025-03-14) |
| denver | 39.75, -105.0, 1599 | 365 | 0 | 34 | 58.5 | 110 | 500.3 | 63.0 (2025-03-04) |
| dallas | 32.75, -96.75, 137 | 365 | 0 | 2 | 11.1 | 29 | 1008.4 | 82.8 (2025-03-04) |
| houston | 29.75, -95.25, 20 | 365 | 0 | 2 | 8.1 | 13 | 1304.8 | 72.4 (2025-04-02) |
| miami | 25.75, -80.25, 5 | 365 | 0 | 0 | 0.0 | 0 | 1248.1 | 58.3 (2025-12-15) |
