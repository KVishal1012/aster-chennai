# Chennai Transit Equity Executive Briefing (சென்னை)

**City ID:** `in-tn-chennai` · **Metric CRS:** `EPSG:32644` · **Edition:** `ASTER_LAB_PRIVATE` · **Snapshot Built (UTC):** `2026-11-21T19:58:55.379479+00:00` · **WorldPop 100 m Attached:** `Yes`

## Mandatory Methodological Disclosures

- **Scheduled != Observed**: Scheduled != Observed: All GTFS screening metrics reflect scheduled timetable departures, not observed real-time vehicle arrivals or headway adherence.
- **Modelled 2025 WorldPop estimates**: Modelled 2025 WorldPop estimates: Population coverage figures use modelled 2025 WorldPop 100 m gridded population estimates (CC-BY-4.0), not official Census of India enumerations.
- **Planned Phase 2 & OR-Tools loops separate from operating service**: Planned Phase 2 & OR-Tools loops separate from operating service: CMRL Phase 2 corridors (planned_under_construction_simulation) and OR-Tools proposed MTC feeder loops are planning simulations and are strictly excluded from operating transit coverage metrics.
- **OpenStreetMap Attribution (ODbL-1.0)**: © OpenStreetMap contributors (ODbL-1.0): Street-network walkshed barrier audits use OpenStreetMap pedestrian network data under ODbL-1.0 as a context-only physical barrier audit layer.

> **Active vs. Expired GTFS Calendars:** 1 expired service calendar(s) detected in upstream GTFS (`CMRL-WD` (20210420–20211231)). Operating ward rankings below default to `active_only`.

## 1. Citywide Transit Coverage Summary (`active_only` vs. `all_including_expired`)

| Calendar Mode | Window | Walk Ring | Active Stops | Frequent Stops (≥4/hr) | Area Any % | Area Frequent % | Pop Any % | Pop Frequent % |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `active_only` | Weekday Morning Peak | 400 m | 5,530 | 3,259 | 67.0% | 57.6% | 67.0% | 53.4% |
| `active_only` | Weekday Morning Peak | 800 m | 5,530 | 3,259 | 91.6% | 86.4% | 90.5% | 79.9% |
| `active_only` | Weekday Morning Peak | 1,600 m | 5,530 | 3,259 | 99.4% | 98.4% | 97.9% | 91.7% |
| `active_only` | Weekday Evening Peak | 400 m | 5,445 | 3,204 | 66.8% | 56.9% | 66.7% | 52.9% |
| `active_only` | Weekday Evening Peak | 800 m | 5,445 | 3,204 | 91.6% | 85.9% | 90.2% | 79.6% |
| `active_only` | Weekday Evening Peak | 1,600 m | 5,445 | 3,204 | 99.4% | 98.4% | 97.4% | 91.8% |
| `active_only` | Saturday Midday | 400 m | 5,239 | 3,132 | 66.5% | 57.7% | 66.2% | 53.0% |
| `active_only` | Saturday Midday | 800 m | 5,239 | 3,132 | 91.5% | 87.0% | 89.6% | 79.5% |
| `active_only` | Saturday Midday | 1,600 m | 5,239 | 3,132 | 99.4% | 98.4% | 96.7% | 91.3% |
| `active_only` | Weekday Late Evening | 400 m | 4,699 | 2,328 | 65.5% | 54.0% | 64.8% | 48.3% |
| `active_only` | Weekday Late Evening | 800 m | 4,699 | 2,328 | 90.9% | 84.0% | 88.3% | 74.4% |
| `active_only` | Weekday Late Evening | 1,600 m | 4,699 | 2,328 | 99.1% | 97.6% | 96.3% | 88.2% |
| `all_including_expired` | Weekday Morning Peak | 400 m | 5,529 | 3,258 | 67.0% | 57.6% | 67.0% | 53.4% |
| `all_including_expired` | Weekday Morning Peak | 800 m | 5,529 | 3,258 | 91.6% | 86.4% | 90.5% | 79.9% |
| `all_including_expired` | Weekday Morning Peak | 1,600 m | 5,529 | 3,258 | 99.4% | 98.4% | 97.9% | 91.7% |
| `all_including_expired` | Weekday Evening Peak | 400 m | 5,444 | 3,203 | 66.8% | 56.9% | 66.7% | 52.9% |
| `all_including_expired` | Weekday Evening Peak | 800 m | 5,444 | 3,203 | 91.6% | 85.9% | 90.2% | 79.6% |
| `all_including_expired` | Weekday Evening Peak | 1,600 m | 5,444 | 3,203 | 99.4% | 98.4% | 97.4% | 91.8% |
| `all_including_expired` | Saturday Midday | 400 m | 5,238 | 3,131 | 66.5% | 57.7% | 66.2% | 53.0% |
| `all_including_expired` | Saturday Midday | 800 m | 5,238 | 3,131 | 91.5% | 87.0% | 89.6% | 79.5% |
| `all_including_expired` | Saturday Midday | 1,600 m | 5,238 | 3,131 | 99.4% | 98.4% | 96.7% | 91.3% |
| `all_including_expired` | Weekday Late Evening | 400 m | 4,696 | 2,257 | 65.5% | 53.9% | 64.8% | 48.2% |
| `all_including_expired` | Weekday Late Evening | 800 m | 4,696 | 2,257 | 90.9% | 84.0% | 88.3% | 74.4% |
| `all_including_expired` | Weekday Late Evening | 1,600 m | 4,696 | 2,257 | 99.1% | 97.6% | 96.3% | 88.2% |

## 2. GCC vs. Outer CMA Regional Screening Summary

| Calendar Mode | Jurisdiction | Window | Walk Ring | Area km² | Modelled Pop | Area Any % | Area Frequent % | Pop Any % | Pop Frequent % |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `active_only` | `in-tn-cma-other` | Weekday Late Evening | 400 m | 761.92 | 2,592,075 | 34.9% | 18.2% | 59.8% | 36.7% |
| `active_only` | `in-tn-cma-other` | Weekday Late Evening | 800 m | 761.92 | 2,592,075 | 69.2% | 40.1% | 88.9% | 66.2% |
| `active_only` | `in-tn-cma-other` | Weekday Late Evening | 1,600 m | 761.92 | 2,592,075 | 94.9% | 68.6% | 98.3% | 87.0% |
| `active_only` | `in-tn-cma-other` | Saturday Midday | 400 m | 761.92 | 2,592,075 | 36.1% | 21.7% | 61.2% | 42.3% |
| `active_only` | `in-tn-cma-other` | Saturday Midday | 800 m | 761.92 | 2,592,075 | 70.4% | 46.9% | 89.8% | 73.9% |
| `active_only` | `in-tn-cma-other` | Saturday Midday | 1,600 m | 761.92 | 2,592,075 | 94.3% | 75.6% | 98.3% | 92.2% |
| `active_only` | `in-tn-cma-other` | Weekday Morning Peak | 400 m | 761.92 | 2,592,075 | 36.8% | 22.7% | 61.8% | 43.8% |
| `active_only` | `in-tn-cma-other` | Weekday Morning Peak | 800 m | 761.92 | 2,592,075 | 71.9% | 48.8% | 90.6% | 75.5% |
| `active_only` | `in-tn-cma-other` | Weekday Morning Peak | 1,600 m | 761.92 | 2,592,075 | 96.1% | 77.0% | 99.5% | 93.0% |
| `active_only` | `in-tn-cma-other` | Weekday Evening Peak | 400 m | 761.92 | 2,592,075 | 36.4% | 22.7% | 61.6% | 43.1% |
| `active_only` | `in-tn-cma-other` | Weekday Evening Peak | 800 m | 761.92 | 2,592,075 | 70.9% | 49.5% | 90.2% | 75.1% |
| `active_only` | `in-tn-cma-other` | Weekday Evening Peak | 1,600 m | 761.92 | 2,592,075 | 94.9% | 78.3% | 98.9% | 93.4% |
| `all_including_expired` | `in-tn-cma-other` | Weekday Late Evening | 400 m | 761.92 | 2,592,075 | 34.9% | 18.2% | 59.8% | 36.7% |
| `all_including_expired` | `in-tn-cma-other` | Weekday Late Evening | 800 m | 761.92 | 2,592,075 | 69.2% | 40.1% | 88.9% | 66.2% |
| `all_including_expired` | `in-tn-cma-other` | Weekday Late Evening | 1,600 m | 761.92 | 2,592,075 | 94.9% | 68.6% | 98.3% | 87.0% |
| `all_including_expired` | `in-tn-cma-other` | Saturday Midday | 400 m | 761.92 | 2,592,075 | 36.1% | 21.7% | 61.2% | 42.3% |
| `all_including_expired` | `in-tn-cma-other` | Saturday Midday | 800 m | 761.92 | 2,592,075 | 70.4% | 46.9% | 89.8% | 73.9% |
| `all_including_expired` | `in-tn-cma-other` | Saturday Midday | 1,600 m | 761.92 | 2,592,075 | 94.3% | 75.6% | 98.3% | 92.2% |
| `all_including_expired` | `in-tn-cma-other` | Weekday Morning Peak | 400 m | 761.92 | 2,592,075 | 36.8% | 22.7% | 61.8% | 43.8% |
| `all_including_expired` | `in-tn-cma-other` | Weekday Morning Peak | 800 m | 761.92 | 2,592,075 | 71.9% | 48.8% | 90.6% | 75.5% |
| `all_including_expired` | `in-tn-cma-other` | Weekday Morning Peak | 1,600 m | 761.92 | 2,592,075 | 96.1% | 77.0% | 99.5% | 93.0% |
| `all_including_expired` | `in-tn-cma-other` | Weekday Evening Peak | 400 m | 761.92 | 2,592,075 | 36.4% | 22.7% | 61.6% | 43.1% |
| `all_including_expired` | `in-tn-cma-other` | Weekday Evening Peak | 800 m | 761.92 | 2,592,075 | 70.9% | 49.5% | 90.2% | 75.1% |
| `all_including_expired` | `in-tn-cma-other` | Weekday Evening Peak | 1,600 m | 761.92 | 2,592,075 | 94.9% | 78.3% | 98.9% | 93.4% |

## 3. Top 15 Underserved GCC Wards (800 m · Weekday AM · `active_only`)

| Rank | Ward | Zone | Area (km²) | Modelled 2025 Pop | Frequent Pop % | Frequent Area % | Any Service Area % |
| ---: | :--- | :--- | ---: | ---: | ---: | ---: | ---: |
| 1 | Ward 17 (`GCC-WARD-017`) | Zone II (MANALI) | 6.65 | 16,735 | 2.3% | 3.8% | 89.8% |
| 2 | Ward 29 (`GCC-WARD-029`) | Zone III (MADHAVARAM) | 2.16 | 10,795 | 66.8% | 44.9% | 89.0% |
| 3 | Ward 189 (`GCC-WARD-189`) | Zone XIV (PERUNGUDI) | 10.91 | 32,113 | 67.8% | 63.6% | 63.6% |
| 4 | Ward 34 (`GCC-WARD-034`) | Zone IV (TONDIARPET) | 2.37 | 24,575 | 67.8% | 64.9% | 100.0% |
| 5 | Ward 79 (`GCC-WARD-079`) | Zone VII (AMBATTUR) | 2.06 | 19,520 | 69.4% | 59.3% | 100.0% |
| 6 | Ward 148 (`GCC-WARD-148`) | Zone XI (VALASARAVAKKAM) | 0.92 | 10,571 | 71.7% | 70.6% | 100.0% |
| 7 | Ward 156 (`GCC-WARD-156`) | Zone XII (ALANDUR) | 3.17 | 34,531 | 72.4% | 73.1% | 96.3% |
| 8 | Ward 21 (`GCC-WARD-021`) | Zone II (MANALI) | 1.95 | 17,225 | 73.0% | 75.5% | 79.8% |
| 9 | Ward 16 (`GCC-WARD-016`) | Zone II (MANALI) | 9.99 | 29,898 | 73.8% | 39.8% | 53.8% |
| 10 | Ward 186 (`GCC-WARD-186`) | Zone XIV (PERUNGUDI) | 1.85 | 18,568 | 75.0% | 70.0% | 70.7% |
| 11 | Ward 22 (`GCC-WARD-022`) | Zone III (MADHAVARAM) | 3.99 | 24,672 | 75.7% | 63.3% | 89.8% |
| 12 | Ward 28 (`GCC-WARD-028`) | Zone III (MADHAVARAM) | 3.18 | 18,418 | 75.8% | 74.5% | 100.0% |
| 13 | Ward 24 (`GCC-WARD-024`) | Zone III (MADHAVARAM) | 4.71 | 34,590 | 75.9% | 75.3% | 97.5% |
| 14 | Ward 145 (`GCC-WARD-145`) | Zone XI (VALASARAVAKKAM) | 1.80 | 20,344 | 79.7% | 79.1% | 100.0% |
| 15 | Ward 83 (`GCC-WARD-083`) | Zone VII (AMBATTUR) | 6.84 | 40,076 | 80.2% | 59.7% | 86.0% |

## 4. Top 15 Wait-Time Gap Wards (`any_service_area_pct - frequent_service_area_pct` · 800 m · Weekday AM · `active_only`)

| Rank | Ward | Zone | Any Service Area % | Frequent Service Area % | Wait-Time Gap (pp) | Frequent Pop % |
| ---: | :--- | :--- | ---: | ---: | ---: | ---: |
| 1 | Ward 17 (`GCC-WARD-017`) | Zone II (MANALI) | 89.8% | 3.8% | +86.0 pp | 2.3% |
| 2 | Ward 29 (`GCC-WARD-029`) | Zone III (MADHAVARAM) | 89.0% | 44.9% | +44.1 pp | 66.8% |
| 3 | Ward 79 (`GCC-WARD-079`) | Zone VII (AMBATTUR) | 100.0% | 59.3% | +40.7 pp | 69.4% |
| 4 | Ward 34 (`GCC-WARD-034`) | Zone IV (TONDIARPET) | 100.0% | 64.9% | +35.1 pp | 67.8% |
| 5 | Ward 148 (`GCC-WARD-148`) | Zone XI (VALASARAVAKKAM) | 100.0% | 70.6% | +29.4 pp | 71.7% |
| 6 | Ward 22 (`GCC-WARD-022`) | Zone III (MADHAVARAM) | 89.8% | 63.3% | +26.6 pp | 75.7% |
| 7 | Ward 83 (`GCC-WARD-083`) | Zone VII (AMBATTUR) | 86.0% | 59.7% | +26.3 pp | 80.2% |
| 8 | Ward 28 (`GCC-WARD-028`) | Zone III (MADHAVARAM) | 100.0% | 74.5% | +25.5 pp | 75.8% |
| 9 | Ward 156 (`GCC-WARD-156`) | Zone XII (ALANDUR) | 96.3% | 73.1% | +23.2 pp | 72.4% |
| 10 | Ward 24 (`GCC-WARD-024`) | Zone III (MADHAVARAM) | 97.5% | 75.3% | +22.2 pp | 75.9% |
| 11 | Ward 145 (`GCC-WARD-145`) | Zone XI (VALASARAVAKKAM) | 100.0% | 79.1% | +20.9 pp | 79.7% |
| 12 | Ward 37 (`GCC-WARD-037`) | Zone IV (TONDIARPET) | 87.1% | 68.0% | +19.1 pp | 97.8% |
| 13 | Ward 86 (`GCC-WARD-086`) | Zone VII (AMBATTUR) | 100.0% | 81.7% | +18.3 pp | 88.8% |
| 14 | Ward 143 (`GCC-WARD-143`) | Zone XI (VALASARAVAKKAM) | 100.0% | 83.6% | +16.4 pp | 86.1% |
| 15 | Ward 16 (`GCC-WARD-016`) | Zone II (MANALI) | 53.8% | 39.8% | +14.0 pp | 73.8% |

## 5. Top 15 Late-Evening Service Drop-Off Wards (`weekday_am` → `late_evening` · 800 m)

| Rank | Ward | Zone | Weekday AM Frequent Area % | Late Evening Frequent Area % | Evening Drop-Off (pp) |
| ---: | :--- | :--- | ---: | ---: | ---: |
| 1 | Ward 157 (`GCC-WARD-157`) | Zone XII (ALANDUR) | 78.5% | 24.5% | -54.1 pp |
| 2 | Ward 148 (`GCC-WARD-148`) | Zone XI (VALASARAVAKKAM) | 70.6% | 25.6% | -45.0 pp |
| 3 | Ward 147 (`GCC-WARD-147`) | Zone XI (VALASARAVAKKAM) | 100.0% | 58.1% | -41.9 pp |
| 4 | Ward 146 (`GCC-WARD-146`) | Zone XI (VALASARAVAKKAM) | 100.0% | 65.5% | -34.5 pp |
| 5 | Ward 156 (`GCC-WARD-156`) | Zone XII (ALANDUR) | 73.1% | 41.1% | -31.9 pp |
| 6 | Ward 166 (`GCC-WARD-166`) | Zone XII (ALANDUR) | 97.3% | 70.1% | -27.1 pp |
| 7 | Ward 149 (`GCC-WARD-149`) | Zone XI (VALASARAVAKKAM) | 99.7% | 81.1% | -18.6 pp |
| 8 | Ward 168 (`GCC-WARD-168`) | Zone XIV (PERUNGUDI) | 100.0% | 86.6% | -13.4 pp |
| 9 | Ward 64 (`GCC-WARD-064`) | Zone VI (THIRU-VI-KA-NAGAR) | 100.0% | 88.4% | -11.6 pp |
| 10 | Ward 65 (`GCC-WARD-065`) | Zone VI (THIRU-VI-KA-NAGAR) | 100.0% | 88.5% | -11.4 pp |
| 11 | Ward 144 (`GCC-WARD-144`) | Zone XI (VALASARAVAKKAM) | 100.0% | 89.6% | -10.4 pp |
| 12 | Ward 108 (`GCC-WARD-108`) | Zone VIII (ANNANAGAR) | 100.0% | 89.9% | -10.1 pp |
| 13 | Ward 27 (`GCC-WARD-027`) | Zone III (MADHAVARAM) | 96.0% | 88.2% | -7.9 pp |
| 14 | Ward 7 (`GCC-WARD-007`) | Zone I (THIRUVOTTIYUR) | 77.6% | 69.8% | -7.8 pp |
| 15 | Ward 28 (`GCC-WARD-028`) | Zone III (MADHAVARAM) | 74.5% | 68.1% | -6.4 pp |

## 6. Proposed MTC Mini-Bus Feeder Loops (OR-Tools Simulation — Separate from Operating Service)

> **Disclosure:** Planned Phase 2 & OR-Tools loops separate from operating service. These synthesized feeder loops are mathematical routing proposals and are never counted in operating GTFS metrics.

| Scenario | Hub Station | Operator | Prior Feeder Grade | Stops Visited | Road Length (km) | Cycle Time (min) | Modelled Demand Served |
| :--- | :--- | :--- | :--- | ---: | ---: | ---: | ---: |
| `proposed_feeder_optimization` | KOYAMBEDU (`CMRL-210_3`) | `CMRL_P1` | `weak` | 6 | 6.99 | 26.9 | 22,268 |
| `proposed_feeder_optimization` | KORUKKUPET (`SRR-KOK_P_2`) | `SRR` | `weak` | 6 | 6.41 | 25.0 | 21,715 |
| `proposed_feeder_optimization` | LIGHT HOUSE (`SRR-MLHS_P_3`) | `SRR` | `isolated` | 5 | 6.82 | 25.7 | 19,056 |
| `proposed_feeder_optimization` | GREENWAYS ROAD (`SRR-GWYR_P_2`) | `SRR` | `weak` | 5 | 6.76 | 25.5 | 18,931 |
| `proposed_feeder_optimization` | ST.THOMAS MOUNT (`CMRL-217_1`) | `CMRL_P1` | `isolated` | 5 | 6.95 | 26.2 | 17,956 |
| `proposed_feeder_optimization` | VILLIVAKKAM (`SRR-VLK_P_3`) | `SRR` | `isolated` | 5 | 6.61 | 25.0 | 17,473 |
| `proposed_feeder_optimization` | PATTARAVAKKAM (`SRR-PVM_P_1`) | `SRR` | `weak` | 5 | 6.56 | 24.9 | 17,470 |
| `proposed_feeder_optimization` | CHENNAI CHETPAT (`SRR-MSC_P_2`) | `SRR` | `isolated` | 4 | 5.91 | 22.1 | 16,403 |
| `proposed_feeder_optimization` | MAMBALAM (`SRR-MBM_P_3`) | `SRR` | `isolated` | 4 | 6.36 | 23.6 | 16,281 |
| `proposed_feeder_optimization` | CHENNAI PARK TOWN (`SRR-MPKT`) | `SRR` | `isolated` | 4 | 6.69 | 24.7 | 15,789 |
| `proposed_feeder_optimization` | PERAMBUR CARRIAGE WORKS (`SRR-PCW_P_4`) | `SRR` | `isolated` | 4 | 6.88 | 25.3 | 14,275 |
| `proposed_feeder_optimization` | TARAMANI (`SRR-TRMN_P_3`) | `SRR` | `weak` | 4 | 6.79 | 25.0 | 13,830 |

## 7. CMRL Phase 2 Planned Corridors Impact (`planned_under_construction_simulation`)

> **Simulation Tag (`planned_under_construction_simulation`):** Planned Phase 2 & OR-Tools loops separate from operating service. CMRL Phase 2 stations are under construction and are evaluated strictly as a before-vs-after simulation.

| Scenario Tag | Walk Ring | P1 Stations | P2 Planned Stations | Baseline Area % | Combined Area % | Incremental Area (km² / %) | Incremental Modelled Pop | Wards Gaining Access |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `planned_under_construction_simulation` | 400 m | 254 | 34 | 5.7% | 7.6% | +8.39 km² (+2.0%) | +124,702 (+1.6%) | 45 |
| `planned_under_construction_simulation` | 800 m | 254 | 34 | 15.4% | 22.5% | +30.33 km² (+7.1%) | +435,008 (+5.8%) | 72 |
| `planned_under_construction_simulation` | 1,600 m | 254 | 34 | 30.0% | 48.9% | +80.79 km² (+18.9%) | +1,062,888 (+14.1%) | 85 |

## 8. OpenStreetMap Street-Network vs. Euclidean Walkshed Barrier Audit (`ODbL-1.0`)

> **Attribution:** `© OpenStreetMap contributors (ODbL-1.0)` — Context-only physical barrier audit comparing Euclidean buffers against walkable street networks.

_No `osm_walkshed_audit` table present in this DuckDB snapshot._

## 9. Data Provenance, Source Receipts & Exclusions Ledger

### Qualified Source Receipts

| Source Key | Licence | SHA-256 (prefix) | Input Rows | Accepted Rows | Excluded Rows | Retrieved (UTC) |
| :--- | :--- | :--- | ---: | ---: | ---: | :--- |
| `chennai_unified_gtfs` | `MIT (ungalsoththu/ChennaiGTFS)` | `140300f401a23610…` | 54,989 | 54,987 | 2 | `2026-11-20T23:08:57.767097+00:00` |
| `cmrl_official_headways` | `Public Official Timetable (CMRL)` | `c1798385172363ac…` | 81 | 36,466 | 0 | `2026-11-21T19:57:03.520913+00:00` |
| `gcc_wards_200` | `CC-BY-SA-2.5-IN (Transparent Chennai / DataMeet)` | `2dff80b6f514e644…` | 201 | 200 | 1 | `2026-11-20T23:09:22.120993+00:00` |
| `worldpop_india_100m` | `CC-BY-4.0 (WorldPop)` | `dc0e8372acb61d1b…` | 316,800 | 194,184 | 122,616 | `2026-11-21T13:18:49.830242+00:00` |

### Exclusions Ledger (3 total excluded records)

| Source Key | Record ID | Reason Code | Detail |
| :--- | :--- | :--- | :--- |
| `chennai_unified_gtfs` | `'MTC-test '` | `malformed_service_id:leading_or_trailing_whitespace` | Quarantined calendar.txt row with service_id='MTC-test ' |
| `chennai_unified_gtfs` | `"MTC-'/><script>alert(1)</script>"` | `malformed_service_id:xss_or_html_injection_pattern` | Quarantined calendar.txt row with service_id="MTC-'/><script>alert(1)</script>" |
| `gcc_wards_200` | `Ward_0` | `non_gcc_enclave` | Reconciled 201st polygon Ward_No=0 (Zone_No='-', Zone_Name='St. Thomas Mount') outside 1..200 GCC wards; classified as non-GCC enclave (in-tn-cma-other), not silently merged into GCC. |
