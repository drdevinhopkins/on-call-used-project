# On-Call Used For Busy Analysis

This project identifies hourly timestamps when the ED on-call physician appears to have been called in for busy volume, using the scheduling export plus physician billing data.

## Data Sources

- `shift schedules/hourly_shifts.csv`
  - Hourly schedule from 2021 onward.
  - On-call columns are `OC1`, `OC2`, `WOC1`, `WOC2`, and `WOC3`.
- `shift schedules/all_shifts.csv`
  - Shift-level schedule export used to map schedule names to billing names.
- `billing data/*.csv`
  - Physician billing exports.
  - Billing timestamps represent the initial interaction with a new patient.
- `flow data/allDataWithCalculatedColumns.csv`
  - Hourly ED flow data.
  - Key variables used here:
    - `total_tbs`: total patients waiting to see a doctor.
    - `vert_tbs`: vertical/ambulatory patients waiting to see a doctor.
    - `pod_tbs`: pod/stretcher patients waiting to see a doctor.

## Important Interpretation Rules

- Empty on-call cells in the schedule are not busy call-ins.
- Empty on-call cells usually mean the on-call physician was moved into a full shift to cover a sick call.
- Busy call-ins are inferred when:
  - a physician remains listed in an on-call column, and
  - that physician has billing activity during the on-call period, and
  - that physician is not simultaneously scheduled in a regular non-on-call shift.

## Labeling Approach

The main script is:

```text
analyze_on_call_busy.py
```

The script:

1. Loads hourly schedule data from `hourly_shifts.csv`.
2. Loads billing timestamps for each physician from `billing data/*.csv`.
3. Matches schedule physician names to billing physician names.
4. Finds hours where an on-call physician billed new patients while still listed as on-call.
5. Excludes billing activity if the physician was also scheduled in a regular shift during that same hour.
6. Excludes likely shift-boundary spillover:
   - isolated one-hour candidate,
   - immediately after a regular scheduled hour for that physician.
7. Converts billing-hour detections into busy on-call blocks:
   - the block starts at the first billing hour,
   - ends at the last billing hour,
   - quiet hours between billing timestamps are included as inferred busy hours.
8. Excludes single-patient on-call episodes, since those likely represent one-off care such as a friend/family member rather than being called in for busy volume.

## Generated Files

- `on_call_busy_hours_since_2022.csv`
  - Detailed busy on-call hours.
  - Includes physician, on-call slot, billing counts, block start/end, scheduled on-call start/end, and whether an hour was inferred between billing timestamps.

- `on_call_busy_unique_timestamps_since_2022.csv`
  - One row per timestamp where busy on-call was used.

- `hourly_oncall_used_for_busy_since_2022.csv`
  - Every hourly timestamp since 2022.
  - Column `oncall-used-for-busy` is `1` if busy on-call was used, otherwise `0`.

- `on_call_busy_excluded_candidates_since_2022.csv`
  - Audit file for excluded candidates.
  - Includes shift-boundary spillover exclusions and single-patient episode exclusions.

- `on_call_busy_episodes_2025.csv`
  - Episode-level busy on-call blocks for 2025.

- `on_call_busy_doctor_summary_2025.csv`
  - Doctor-level 2025 summary.

- `on_call_busy_hourly_summary_2025.csv`
  - 2025 call-in episode counts by start hour.

- `on_call_busy_summary_2025.txt`
  - Human-readable 2025 summary.

## Overall Label Results

After applying the episode-based logic:

```text
Candidate billing-hour hits: 1094
Excluded likely shift-end spillover: 6
Excluded single-patient episodes: 13
Final busy on-call doctor-hours: 1150
Unique hourly timestamps: 1146
Inferred gap hours inside busy blocks: 75
```

The final hourly label file contains:

```text
Rows: 38,287
First timestamp: 2022-01-01 00:00:00
Last timestamp: 2026-05-15 06:00:00
0 values: 37,141
1 values: 1,146
```

## 2025 Results

For 2025:

```text
Call-in episodes: 40
Total on-call busy hours: 190
Total new patients billed: 441
Average duration per call-in: 4.75 hours
Average new patients per call-in: 11.03
```

Most often called in:

```text
AlanAzuelos      5
JuliaBernard     4
TanLe            3
MadisonMeehan    3
```

Most new patients seen while on-call:

```text
JuliaBernard      53
AlanAzuelos       43
TanLe             34
JonathanSimons    25
MartaYesgat       24
MadisonMeehan     24
```

Call-in starts were concentrated in the late afternoon and evening:

```text
12:00-15:00   6 episodes
16:00-19:00  24 episodes
20:00-23:00  10 episodes
```

Other 2025 observations:

```text
Saturday had the most call-ins: 14
August and September were busiest: 8 episodes each
OC1 accounted for 21 episodes
WOC1 accounted for 18 episodes
OC2 accounted for 1 episode
```

The largest single 2025 episode was:

```text
JuliaBernard
2025-02-08 12:00:00 to 2025-02-08 18:00:00
30 new patients over 7 hours
```

## Relationship With TBS

The busy on-call label was joined to `flow data/allDataWithCalculatedColumns.csv` by hourly `ds`.

Across the joined data since 2022:

```text
Correlation with oncall-used-for-busy:
total_tbs   0.2045
vert_tbs    0.2009
pod_tbs     0.1244
```

Average TBS when busy on-call was used versus not used:

```text
                 Busy on-call used   Not used   Difference
total_tbs              37.38          23.02       +14.36
vert_tbs               30.90          18.85       +12.05
pod_tbs                 6.48           4.17        +2.31
```

At busy on-call episode starts:

```text
total_tbs mean   41.02
vert_tbs mean    33.82
pod_tbs mean      7.20
```

Compared with non-busy hours:

```text
total_tbs mean   23.02
vert_tbs mean    18.85
pod_tbs mean      4.17
```

Lagged TBS was more predictive than same-hour TBS:

```text
total_tbs correlation:
same hour   0.2045
1h before   0.2334
2h before   0.2466
3h before   0.2441

vert_tbs correlation:
same hour   0.2009
1h before   0.2284
2h before   0.2398
3h before   0.2360
```

For 2025 only:

```text
                 Busy on-call used   Not used   Difference
total_tbs              38.37          23.44       +14.93
vert_tbs               32.28          19.15       +13.12
pod_tbs                 6.09           4.29        +1.80
```

## Conclusions

- Busy on-call use is associated with higher TBS, especially `total_tbs` and `vert_tbs`.
- The relationship with `pod_tbs` is positive but weaker.
- Busy call-ins appear more related to vertical/ambulatory waiting room pressure than pod/stretcher pressure.
- TBS from 1-3 hours earlier is more associated with busy on-call use than same-hour TBS, which is useful for forecasting.
- The strongest lag signal was around 2 hours before the busy on-call label.
- In 2025, call-ins were mostly late afternoon/evening events.
- Weekend call-ins were fewer than weekday call-ins but somewhat heavier on average.
- August and September were the busiest months for call-ins in 2025.

## Suggested Forecasting Features

Potentially useful features for forecasting `oncall-used-for-busy`:

```text
hour_of_day
day_of_week
is_weekend_or_holiday
month
total_tbs
vert_tbs
pod_tbs
total_tbs_lag_1h
total_tbs_lag_2h
total_tbs_lag_3h
vert_tbs_lag_1h
vert_tbs_lag_2h
vert_tbs_lag_3h
scheduled_physician_count_excluding_on_call
on_call_available_count
```
