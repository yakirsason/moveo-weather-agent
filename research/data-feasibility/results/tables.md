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

## A. Hub profiles: building ALRB, % of county building value per year (NRI v1.20.0, December 2025)

This is a building-loss prioritization index, not a probability of logistics disruption or a forecast of company loss. Values use 3 significant figures. `0` = FEMA 'No Expected Annual Losses' (a real zero). `N/A` = FEMA 'Not Applicable' (null in the API), which contributes 0 to the aggregate only and stays flagged.

| Hub | WNTW | CWAV | ISTM | IFLD | CFLD | HRCN | TRND | HAIL | SWND | HWAV | Aggregate (10) | Dominant | Completeness |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| Chicago, IL | 0.000116 | 2.77e-07 | 0.000153 | 0.109 | 3.48e-06 | 5.63e-06 | 0.0115 | 0.00108 | 0.00016 | 2.1e-06 | **0.122** | IFLD (89%) | complete |
| Minneapolis, MN | 0.000132 | 1.19e-06 | 0.000125 | 0.063 | N/A | N/A | 0.0134 | 0.0104 | 0.0023 | 3.31e-07 | **0.0894** | IFLD (71%) | complete |
| Detroit, MI | 0.000128 | 5.07e-07 | 0.000593 | 0.0664 | 2.24e-05 | 3.29e-05 | 0.00581 | 2.95e-05 | 0.00188 | 2.14e-07 | **0.0749** | IFLD (89%) | complete |
| St. Louis, MO | 6.94e-05 | 2.24e-07 | 0.000464 | 0.122 | N/A | 1.77e-05 | 0.016 | 0.00145 | 0.00168 | 7.45e-07 | **0.142** | IFLD (86%) | complete |
| Denver, CO | 0.000109 | 5.89e-05 | 4.48e-06 | 0.0688 | N/A | N/A | 0.0139 | 0.0518 | 0.00089 | 1.92e-07 | **0.136** | IFLD (51%) | complete |
| Dallas, TX | 5.38e-05 | 6.3e-05 | 0.000578 | 0.0725 | N/A | 0.000144 | 0.0197 | 0.0292 | 0.000332 | 3.62e-07 | **0.123** | IFLD (59%) | complete |
| Houston, TX | 8.85e-06 | 7.6e-05 | 0.000416 | 0.13 | 0.000257 | 0.051 | 0.0075 | 0.000184 | 0.000451 | 2.79e-07 | **0.189** | IFLD (68%) | complete |
| Miami, FL | 0 | 0.000173 | N/A | 0.0749 | 0.00508 | 0.0807 | 0.00212 | 0.000708 | 2.48e-05 | 1.15e-07 | **0.164** | HRCN (49%) | complete |

### Category aggregates (% per year, 3 s.f.)

`N/A` = every hazard in the category is FEMA 'Not Applicable' for that county. Partly N/A categories sum only the applicable hazards.

| Hub | Winter | Flood | Hurricane | Severe Storm | Heat |
|---|---:|---:|---:|---:|---:|
| Chicago, IL | 0.000269 | 0.109 | 5.63e-06 | 0.0127 | 2.1e-06 |
| Minneapolis, MN | 0.000257 | 0.063 | N/A | 0.0261 | 3.31e-07 |
| Detroit, MI | 0.000721 | 0.0664 | 3.29e-05 | 0.00772 | 2.14e-07 |
| St. Louis, MO | 0.000534 | 0.122 | 1.77e-05 | 0.0191 | 7.45e-07 |
| Denver, CO | 0.000173 | 0.0688 | N/A | 0.0665 | 1.92e-07 |
| Dallas, TX | 0.000695 | 0.0725 | 0.000144 | 0.0493 | 3.62e-07 |
| Houston, TX | 0.000501 | 0.13 | 0.051 | 0.00814 | 2.79e-07 |
| Miami, FL | 0.000173 | 0.08 | 0.0807 | 0.00286 | 1.15e-07 |

### Overall ranking (10-hazard building-loss index)

Tie policy: descending by value at full float64 precision; equal values receive equal ranks (competition ranking 1,2,2,4); stable display order by hub_id; ties listed in tied_with.
'Building-only national percentile' = % of 3,195 comparable US counties with a lower 10-hazard index. This is our computation from FEMA's published ALRB fields, not a FEMA percentile.

| Rank | Hub | Index %/yr | Building-only national percentile | Dominant hazard | Inland Flooding share | Rank if IFLD excluded (diagnostic) |
|---:|---|---:|---:|---|---:|---:|
| 1 | houston | 0.189 | 84.4 | IFLD | 68% | 3 |
| 2 | miami | 0.164 | 77.2 | HRCN | 46% | 1 |
| 3 | st_louis | 0.142 | 67.2 | IFLD | 86% | 6 |
| 4 | denver | 0.136 | 63.4 | IFLD | 51% | 2 |
| 5 | dallas | 0.123 | 53.3 | IFLD | 59% | 4 |
| 6 | chicago | 0.122 | 52.7 | IFLD | 89% | 7 |
| 7 | minneapolis | 0.0894 | 21.3 | IFLD | 71% | 5 |
| 8 | detroit | 0.0749 | 9.1 | IFLD | 89% | 8 |

## B. Midwest winter ranking (WNTW + CWAV + ISTM)

Frequencies use FEMA v1.20 units: all three winter hazards are counted in **event-days per year**, over different record periods (WNTW and CWAV 2005–2024; ISTM 1946–2014). They are shown for context only and never summed.

| Rank | Hub | Winter ALRB %/yr | Winter building EAL (USD/yr) | WNTW ALRB % (share) | CWAV ALRB % (share) | ISTM ALRB % (share) | WNTW event-days/yr | CWAV event-days/yr | ISTM event-days/yr |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | detroit | 0.000721 | 2,570,811 | 0.000128 (17.8%) | 5.07e-07 (0.1%) | 0.000593 (82.1%) | 10.21 | 2.68 | 1.88 |
| 2 | st_louis | 0.000534 | 396,637 | 6.94e-05 (13.0%) | 2.24e-07 (0.0%) | 0.000464 (87.0%) | 8.74 | 1.68 | 1.55 |
| 3 | chicago | 0.000269 | 2,698,204 | 0.000116 (43.1%) | 2.77e-07 (0.1%) | 0.000153 (56.8%) | 14.60 | 4.25 | 0.58 |
| 4 | minneapolis | 0.000257 | 768,676 | 0.000132 (51.2%) | 1.19e-06 (0.5%) | 0.000125 (48.4%) | 16.58 | 8.95 | 0.49 |

Alternative orderings (context only): by_winter_EALB_usd: chicago > detroit > minneapolis > st_louis; by_WNTW_AFREQ_event_days_per_year: minneapolis > chicago > detroit > st_louis; by_CWAV_AFREQ_event_days_per_year: minneapolis > chicago > detroit > st_louis; by_WNTW_RISKS: chicago > minneapolis > detroit > st_louis

## C. Miami-Dade vs Harris (Houston)

| Hazard | Metric | Miami-Dade | Harris |
|---|---|---:|---:|
| Hurricane | ALRB %/yr | 0.0807 | 0.051 |
| | Building EAL (USD/yr) | 289,479,224 | 428,046,822 |
| | Exposure EXPB (USD) / share of county building value | 358,729,132,902 / 100.0% | 838,732,368,396 / 100.0% |
| | Annualized frequency, events/year (Atlantic 1851-2024) | 0.305 | 0.1836 |
| | Historic loss ratio HLRB | 0.002783 | 0.002783 |
| | Building-only national percentile (ours) | 89.9 | 87.2 |
| | FEMA `_ALR_NPCTL` (building+population+agriculture blend) | 85.3 | 83.8 |
| Inland Flooding | ALRB %/yr | 0.0749 | 0.13 |
| | Building EAL (USD/yr) | 268,717,820 | 1,086,745,610 |
| | Exposure EXPB (USD) / share of county building value | 358,306,228,571 / 99.9% | 838,543,904,795 / 100.0% |
| | Annualized frequency, event-days/year (1996-2023) | 4 | 5.143 |
| | Historic loss ratio HLRB | 0.0001875 | 0.000252 |
| | Building-only national percentile (ours) | 42.1 | 85.5 |
| | FEMA `_ALR_NPCTL` (building+population+agriculture blend) | 49.7 | 85.5 |
| Coastal Flooding | ALRB %/yr | 0.00508 | 0.000257 |
| | Building EAL (USD/yr) | 18,240,801 | 2,156,974 |
| | Exposure EXPB (USD) / share of county building value | 181,093,679,480 / 50.5% | 197,921,460,022 / 23.6% |
| | Annualized frequency, modelled events/year (sum of floodplain + high-tide-flooding sub-type frequencies) | 2.25 | 3.761 |
| | Historic loss ratio HLRB | 0.003426 | 0.003426 |
| | Building-only national percentile (ours) | 77.5 | 48.5 |
| | FEMA `_ALR_NPCTL` (building+population+agriculture blend) | 68.2 | 48.3 |

## D. Dallas County breakdown

Overall rank among the 8 hubs: **5 of 8**. Building-only national percentile of the 10-hazard index (ours): 53.3. For reference only, FEMA composite `ALR_NPCTL` (all 18 hazards, building+population+agriculture blend): 29.5. This is not comparable to our index.

| Hazard | ALRB %/yr | Share of Dallas index | Rank among 8 hubs | Building-only national percentile (ours) | FEMA `_ALR_NPCTL` (blend) | FEMA EAL rating |
|---|---:|---:|---:|---:|---:|---|
| IFLD | 0.0725 | 59.14% | 5 | 38.8 | 38.6 | Very High |
| HAIL | 0.0292 | 23.84% | 2 | 97.2 | 98.3 | Very High |
| TRND | 0.0197 | 16.07% | 1 | 85.6 | 97.9 | Very High |
| ISTM | 0.000578 | 0.47% | 2 | 45.8 | 38.8 | Very High |
| SWND | 0.000332 | 0.27% | 6 | 13.7 | 15.5 | Relatively High |
| HRCN | 0.000144 | 0.12% | 3 | 31.5 | 28.9 | Relatively Low |
| CWAV | 6.3e-05 | 0.05% | 3 | 73.4 | 21.0 | Very High |
| WNTW | 5.38e-05 | 0.04% | 6 | 24.7 | 27.2 | Very High |
| HWAV | 3.62e-07 | 0.00% | 3 | 33.4 | 5.1 | Very High |
| CFLD | N/A |  | - | - | - | Not Applicable |

Dallas category ranks among 8: Winter 2, Flood 5, Hurricane 3, Severe Storm 2, Heat 3

## Historical weather 2025 (ERA5 via Open-Meteo, modelled grid cell)

| Hub | Grid cell (lat, lon, elev m) | Days | Nulls | Snow days >0 | Total snow cm | Days Tmin<0 °C | Precip mm | Max daily gust km/h (date) |
|---|---|---:|---:|---:|---:|---:|---:|---|
| chicago | 42.0, -87.75, 241 | 365 | 0 | 45 | 68.7 | 104 | 881.3 | 85.3 (2025-11-26) |
| minneapolis | 45.0, -93.25, 253 | 365 | 0 | 52 | 79.2 | 134 | 839.4 | 73.4 (2025-02-06) |
| detroit | 42.25, -83.0, 182 | 365 | 0 | 48 | 71.8 | 113 | 815.1 | 81.4 (2025-04-03) |
| st_louis | 38.75, -90.25, 145 | 365 | 0 | 19 | 50.4 | 82 | 1087.6 | 86.4 (2025-03-14) |
| denver | 39.75, -105.0, 1599 | 365 | 0 | 34 | 58.5 | 110 | 500.3 | 63.0 (2025-03-04) |
| dallas | 32.75, -96.75, 137 | 365 | 0 | 2 | 11.1 | 29 | 1008.4 | 82.8 (2025-03-04) |
| houston | 29.75, -95.25, 20 | 365 | 0 | 2 | 8.1 | 13 | 1304.8 | 72.4 (2025-04-02) |
| miami | 25.75, -80.25, 5 | 365 | 0 | 0 | 0.0 | 0 | 1248.1 | 58.3 (2025-12-15) |
