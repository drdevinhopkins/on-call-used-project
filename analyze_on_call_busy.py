#!/usr/bin/env python3
import csv
import os
import re
import io
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timedelta


SCHEDULE_PATH = "shift schedules/hourly_shifts.csv"
ALL_SHIFTS_PATH = "shift schedules/all_shifts.csv"
BILLING_DIR = "billing data"
OUTPUT_PATH = "on_call_busy_hours_since_2022.csv"
UNIQUE_HOURS_OUTPUT_PATH = "on_call_busy_unique_timestamps_since_2022.csv"
HOURLY_LABEL_OUTPUT_PATH = "hourly_oncall_used_for_busy_since_2022.csv"
EXCLUDED_OUTPUT_PATH = "on_call_busy_excluded_candidates_since_2022.csv"

ON_CALL_COLUMNS = {"OC1", "OC2", "WOC1", "WOC2", "WOC3"}
START = datetime(2022, 1, 1)

# Billing exports and the scheduling system do not always use identical names.
MANUAL_SCHEDULE_TO_BILLING_KEY = {
    "GregoryMarton": "GREGMARTON",
    "JerryDankoff": "JERRALDDANKOFF",
    "NatashaPoirier": "NATASHAGUERARDPOIRIER",
    "ThuyAnMaiVo": "THUYANMAIVO",
}


def clean_key(value):
    value = unicodedata.normalize("NFKD", value)
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return re.sub(r"[^A-Za-z]", "", value).upper()


def billing_name_key(name):
    # Billing names look like "LAST, FIRST".
    parts = [part.strip() for part in name.split(",", 1)]
    if len(parts) == 2:
        return clean_key(parts[1] + parts[0])
    return clean_key(name)


def parse_billing_timestamp(value):
    match = re.search(r"(\d{4}-\d{2}-\d{2})\s+(\d{2}):(\d{2})", value)
    if not match:
        return None
    date, hour, minute = match.groups()
    return datetime.strptime(f"{date} {hour}:{minute}", "%Y-%m-%d %H:%M")


def load_schedule_name_map():
    schedule_to_key = {}
    with open(ALL_SHIFTS_PATH, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            schedule_name = (row["first_name"] + row["last_name"]).replace(" ", "")
            schedule_to_key.setdefault(
                schedule_name,
                clean_key(row["first_name"] + row["last_name"]),
            )
    schedule_to_key.update(MANUAL_SCHEDULE_TO_BILLING_KEY)
    return schedule_to_key


def load_billing_hours():
    billing_hours = defaultdict(Counter)
    billing_files = {}

    for filename in sorted(os.listdir(BILLING_DIR)):
        if not filename.endswith(".csv"):
            continue
        path = os.path.join(BILLING_DIR, filename)
        with open(path, encoding="utf-8-sig") as source:
            text = source.read().replace("\x00", "")
        with io.StringIO(text, newline="") as f:
            for row in csv.reader(f):
                if len(row) < 5 or not row[2].startswith("Name "):
                    continue
                doctor_key = billing_name_key(row[2][5:].strip())
                timestamp = parse_billing_timestamp(row[4])
                if timestamp is None or timestamp < START:
                    continue
                hour = timestamp.replace(minute=0, second=0, microsecond=0)
                billing_hours[doctor_key][hour] += 1
                billing_files[doctor_key] = filename

    return billing_hours, billing_files


def exclude_likely_spillover(candidates, regular_hours_by_doctor):
    by_doctor_col = defaultdict(list)
    for row in candidates:
        by_doctor_col[(row["doctor"], row["on_call_column"])].append(row)

    excluded_ids = set()
    fmt = "%Y-%m-%d %H:%M:%S"
    for (doctor, _), rows in by_doctor_col.items():
        ordered = sorted(rows, key=lambda row: row["ds"])
        run = []

        def maybe_exclude_run(run_rows):
            if len(run_rows) != 1:
                return
            row = run_rows[0]
            hour = datetime.strptime(row["ds"], fmt)
            if hour - timedelta(hours=1) in regular_hours_by_doctor[doctor]:
                excluded_ids.add(id(row))

        for row in ordered:
            hour = datetime.strptime(row["ds"], fmt)
            if run:
                previous_hour = datetime.strptime(run[-1]["ds"], fmt)
                if hour == previous_hour + timedelta(hours=1):
                    run.append(row)
                    continue
                maybe_exclude_run(run)
            run = [row]
        maybe_exclude_run(run)

    results = []
    excluded = []
    for row in candidates:
        if id(row) in excluded_ids:
            excluded_row = dict(row)
            excluded_row["exclusion_reason"] = (
                "isolated one-hour candidate immediately after regular scheduled hour"
            )
            excluded.append(excluded_row)
        else:
            results.append(row)
    return results, excluded


def build_on_call_block_lookup(on_call_hours):
    block_lookup = {}
    for key, hours in on_call_hours.items():
        ordered = sorted(hours)
        if not ordered:
            continue

        block_start = previous = ordered[0]
        for hour in ordered[1:]:
            if hour == previous + timedelta(hours=1):
                previous = hour
                continue

            cur = block_start
            while cur <= previous:
                block_lookup[(key[0], key[1], cur)] = (block_start, previous)
                cur += timedelta(hours=1)
            block_start = previous = hour

        cur = block_start
        while cur <= previous:
            block_lookup[(key[0], key[1], cur)] = (block_start, previous)
            cur += timedelta(hours=1)

    return block_lookup


def expand_busy_blocks(candidates, on_call_hours):
    fmt = "%Y-%m-%d %H:%M:%S"
    block_lookup = build_on_call_block_lookup(on_call_hours)
    candidates_by_block = defaultdict(list)

    for row in candidates:
        hour = datetime.strptime(row["ds"], fmt)
        block = block_lookup.get((row["doctor"], row["on_call_column"], hour))
        if block is None:
            continue
        candidates_by_block[(row["doctor"], row["on_call_column"], block)].append(row)

    expanded = []
    excluded = []

    for (doctor, on_call_col, (scheduled_start, scheduled_end)), rows in sorted(
        candidates_by_block.items(),
        key=lambda item: (item[0][2][0], item[0][0], item[0][1]),
    ):
        visits_by_hour = {
            datetime.strptime(row["ds"], fmt): int(row["billing_visits_in_hour"])
            for row in rows
        }
        total_visits = sum(visits_by_hour.values())
        first_billing_hour = min(visits_by_hour)
        last_billing_hour = max(visits_by_hour)
        billing_file = rows[0]["billing_file"]

        if total_visits == 1:
            excluded_row = dict(rows[0])
            excluded_row["exclusion_reason"] = (
                "single-patient on-call billing episode, likely not a busy call-in"
            )
            excluded.append(excluded_row)
            continue

        hour = first_billing_hour
        while hour <= last_billing_hour:
            actual_visits = visits_by_hour.get(hour, 0)
            expanded.append(
                {
                    "ds": hour.strftime(fmt),
                    "on_call_column": on_call_col,
                    "doctor": doctor,
                    "billing_visits_in_hour": actual_visits,
                    "block_total_billing_visits": total_visits,
                    "block_start": first_billing_hour.strftime(fmt),
                    "block_end": last_billing_hour.strftime(fmt),
                    "scheduled_on_call_start": scheduled_start.strftime(fmt),
                    "scheduled_on_call_end": scheduled_end.strftime(fmt),
                    "is_inferred_gap_hour": int(actual_visits == 0),
                    "billing_file": billing_file,
                }
            )
            hour += timedelta(hours=1)

    return expanded, excluded


def main():
    schedule_to_key = load_schedule_name_map()
    billing_hours, billing_files = load_billing_hours()

    candidates = []
    on_call_hours = defaultdict(set)
    regular_hours_by_doctor = defaultdict(set)
    missing_billing_keys = Counter()

    with open(SCHEDULE_PATH, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        regular_columns = [c for c in reader.fieldnames if c not in ON_CALL_COLUMNS | {"ds"}]

        for row in reader:
            hour = datetime.strptime(row["ds"], "%Y-%m-%d %H:%M:%S")
            if hour < START:
                continue

            regular_doctors = {
                row[col].strip()
                for col in regular_columns
                if row[col].strip()
            }
            for doctor in regular_doctors:
                regular_hours_by_doctor[doctor].add(hour)

            for on_call_col in sorted(ON_CALL_COLUMNS):
                doctor = row[on_call_col].strip()
                if not doctor:
                    continue
                on_call_hours[(doctor, on_call_col)].add(hour)

                billing_key = schedule_to_key.get(doctor, clean_key(doctor))
                if billing_key not in billing_hours:
                    missing_billing_keys[doctor] += 1
                    continue

                visit_count = billing_hours[billing_key].get(hour, 0)
                if visit_count == 0:
                    continue

                # If the physician is also scheduled in a regular slot, the billing
                # activity is ordinary scheduled work, not evidence of a busy call-in.
                if doctor in regular_doctors:
                    continue

                candidates.append(
                    {
                        "ds": hour.strftime("%Y-%m-%d %H:%M:%S"),
                        "on_call_column": on_call_col,
                        "doctor": doctor,
                        "billing_visits_in_hour": visit_count,
                        "billing_file": billing_files.get(billing_key, ""),
                    }
                )

    cleaned_candidates, spillover_excluded = exclude_likely_spillover(
        candidates,
        regular_hours_by_doctor,
    )
    results, singleton_excluded = expand_busy_blocks(cleaned_candidates, on_call_hours)
    excluded = spillover_excluded + singleton_excluded

    with open(OUTPUT_PATH, "w", newline="", encoding="utf-8") as f:
        fieldnames = [
            "ds",
            "on_call_column",
            "doctor",
            "billing_visits_in_hour",
            "block_total_billing_visits",
            "block_start",
            "block_end",
            "scheduled_on_call_start",
            "scheduled_on_call_end",
            "is_inferred_gap_hour",
            "billing_file",
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(results)

    with open(EXCLUDED_OUTPUT_PATH, "w", newline="", encoding="utf-8") as f:
        fieldnames = [
            "ds",
            "on_call_column",
            "doctor",
            "billing_visits_in_hour",
            "billing_file",
            "exclusion_reason",
        ]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(excluded)

    unique_hours = sorted({row["ds"] for row in results})
    with open(UNIQUE_HOURS_OUTPUT_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["ds", "busy_on_call_used"])
        writer.writeheader()
        for hour in unique_hours:
            writer.writerow({"ds": hour, "busy_on_call_used": 1})

    busy_hour_set = set(unique_hours)
    with open(SCHEDULE_PATH, newline="", encoding="utf-8-sig") as source:
        with open(HOURLY_LABEL_OUTPUT_PATH, "w", newline="", encoding="utf-8") as target:
            writer = csv.DictWriter(
                target,
                fieldnames=["ds", "oncall-used-for-busy"],
            )
            writer.writeheader()
            for row in csv.DictReader(source):
                hour = datetime.strptime(row["ds"], "%Y-%m-%d %H:%M:%S")
                if hour < START:
                    continue
                ds = hour.strftime("%Y-%m-%d %H:%M:%S")
                writer.writerow(
                    {
                        "ds": ds,
                        "oncall-used-for-busy": int(ds in busy_hour_set),
                    }
                )

    print(f"Wrote {OUTPUT_PATH}")
    print(f"Wrote {UNIQUE_HOURS_OUTPUT_PATH}")
    print(f"Wrote {HOURLY_LABEL_OUTPUT_PATH}")
    print(f"Wrote {EXCLUDED_OUTPUT_PATH}")
    print(f"candidate on-call doctor-hours before spillover cleanup: {len(candidates)}")
    print(f"excluded likely shift-end spillover doctor-hours: {len(spillover_excluded)}")
    print(f"excluded single-patient episodes: {len(singleton_excluded)}")
    print(f"busy on-call doctor-hours: {len(results)}")
    print(f"unique hourly timestamps: {len(unique_hours)}")
    if results:
        print(f"first timestamp: {unique_hours[0]}")
        print(f"last timestamp: {unique_hours[-1]}")
    if missing_billing_keys:
        print("schedule doctors with no matched billing file:")
        for doctor, hours in missing_billing_keys.most_common():
            print(f"  {doctor}: {hours} on-call hours")


if __name__ == "__main__":
    main()
