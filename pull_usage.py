"""Pull Georgia Power usage data via the Southern Company API."""

import asyncio
import csv
import os
import sys
from calendar import monthrange
from datetime import date, datetime, timedelta
from pathlib import Path

import aiohttp
from dotenv import load_dotenv
from southern_company_api import SouthernCompanyAPI
from southern_company_api.exceptions import (
    CantReachSouthernCompany,
    InvalidLogin,
)


OUTPUT_DIR = Path("output")


def load_credentials():
    load_dotenv()
    username = os.getenv("SOUTHERN_CO_USERNAME")
    password = os.getenv("SOUTHERN_CO_PASSWORD")
    if not username or not password:
        print(
            "Error: SOUTHERN_CO_USERNAME and SOUTHERN_CO_PASSWORD must be set.\n"
            "Copy .env.example to .env and fill in your credentials."
        )
        sys.exit(1)
    return username, password


def month_boundaries(start_date, end_date):
    """Yield (month_start, month_end) pairs from start_date to end_date."""
    y, m = start_date.year, start_date.month
    while date(y, m, 1) <= end_date:
        first = date(y, m, 1)
        last = date(y, m, monthrange(y, m)[1])
        if last > end_date:
            last = end_date
        yield first, last
        m += 1
        if m > 12:
            m = 1
            y += 1


def read_existing_csv(path):
    """Read an existing daily CSV and return a dict keyed by date string."""
    data = {}
    if not path.exists():
        return data
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            data[row["date"]] = (
                row["usage_kwh"],
                row["cost_dollars"],
                row["low_temp_f"],
                row["high_temp_f"],
            )
    return data


def write_daily_csv(path, merged_data):
    """Write sorted daily data to CSV. merged_data is a dict[str, tuple]."""
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["date", "usage_kwh", "cost_dollars", "low_temp_f", "high_temp_f"])
        for dt in sorted(merged_data):
            row = merged_data[dt]
            writer.writerow([dt, row[0], row[1], row[2], row[3]])


def read_existing_hourly_csv(path):
    """Read an existing hourly CSV and return a dict keyed by datetime string."""
    data = {}
    if not path.exists():
        return data
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            data[row["datetime"]] = (
                row["usage_kwh"],
                row["cost_dollars"],
                row["temp_f"],
            )
    return data


def write_hourly_csv(path, merged_data):
    """Write sorted hourly data to CSV. merged_data is a dict[str, tuple]."""
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["datetime", "usage_kwh", "cost_dollars", "temp_f"])
        for dt in sorted(merged_data):
            row = merged_data[dt]
            writer.writerow([dt, row[0], row[1], row[2]])


async def main():
    username, password = load_credentials()
    today = date.today()

    OUTPUT_DIR.mkdir(exist_ok=True)

    async with aiohttp.ClientSession() as session:
        api = SouthernCompanyAPI(username, password, session)
        try:
            await api.connect()
        except InvalidLogin:
            print("Error: Invalid username or password.")
            sys.exit(1)
        except CantReachSouthernCompany:
            print("Error: Cannot reach Southern Company servers. Check your network.")
            sys.exit(1)

        jwt = await api.jwt

        for account in api._accounts:
            acct_num = account.number
            daily_path = OUTPUT_DIR / f"daily_usage_{acct_num}_all.csv"
            print(f"\n--- Account {acct_num} ---")

            # Read existing data
            existing = read_existing_csv(daily_path)

            # Determine fetch start date
            if existing:
                max_date = max(existing)
                # Start from the 1st of the last recorded month (re-fetch partial day)
                parts = max_date.split("-")
                fetch_start = date(int(parts[0]), int(parts[1]), 1)
                print(f"  Existing data: {len(existing)} days through {max_date}")
                print(f"  Fetching from {fetch_start} onward...")
            else:
                # Full backfill ~40 months
                if today.month > 4:
                    fetch_start = date(today.year - 3, today.month - 4, 1)
                else:
                    fetch_start = date(today.year - 4, today.month + 8, 1)
                print("  No existing data — full backfill...")

            # Fetch month-by-month from fetch_start to today
            fetched_count = 0
            for m_start, m_end in month_boundaries(fetch_start, today):
                label = m_start.strftime("%Y-%m")
                try:
                    chunk = await account.get_daily_data(m_start, m_end, jwt)
                    for day in chunk:
                        existing[str(day.date)] = (
                            day.usage,
                            day.cost,
                            day.low_temp,
                            day.high_temp,
                        )
                        fetched_count += 1
                    print(f"    {label}: {len(chunk)} days")
                except Exception:
                    print(f"    {label}: no data")

            if existing:
                write_daily_csv(daily_path, existing)
                print(f"  Written {len(existing)} total days -> {daily_path}")
                print(f"  ({fetched_count} day-records fetched/updated this run)")
            else:
                print("  Warning: No daily data retrieved for any month.")

            # --- Hourly data ---
            hourly_path = OUTPUT_DIR / f"hourly_usage_{acct_num}_all.csv"
            print(f"\n  --- Hourly data for {acct_num} ---")

            hourly_existing = read_existing_hourly_csv(hourly_path)

            # Hourly data available 48h after; end 2 days ago
            hourly_end = today - timedelta(days=2)

            if hourly_existing:
                max_dt_str = max(hourly_existing)
                parts = max_dt_str.split(" ")[0].split("-")
                hourly_fetch_start = date(int(parts[0]), int(parts[1]), 1)
                print(f"  Existing hourly data: {len(hourly_existing)} records through {max_dt_str}")
                print(f"  Fetching from {hourly_fetch_start} onward...")
            else:
                # Full backfill ~40 months
                if today.month > 4:
                    hourly_fetch_start = date(today.year - 3, today.month - 4, 1)
                else:
                    hourly_fetch_start = date(today.year - 4, today.month + 8, 1)
                print("  No existing hourly data — full backfill...")

            hourly_fetched = 0
            for m_start, m_end in month_boundaries(hourly_fetch_start, hourly_end):
                label = m_start.strftime("%Y-%m")
                try:
                    # get_hourly_data needs datetime objects
                    dt_start = datetime.combine(m_start, datetime.min.time())
                    dt_end = datetime.combine(m_end, datetime.min.time())
                    chunk = await account.get_hourly_data(dt_start, dt_end, jwt)
                    for entry in chunk:
                        dt_key = entry.time.strftime("%Y-%m-%d %H:%M:%S")
                        hourly_existing[dt_key] = (
                            entry.usage if entry.usage is not None else "",
                            entry.cost if entry.cost is not None else "",
                            entry.temp if entry.temp is not None else "",
                        )
                        hourly_fetched += 1
                    print(f"    {label}: {len(chunk)} hours")
                except Exception:
                    print(f"    {label}: no data")

            if hourly_existing:
                write_hourly_csv(hourly_path, hourly_existing)
                print(f"  Written {len(hourly_existing)} total hourly records -> {hourly_path}")
                print(f"  ({hourly_fetched} hourly records fetched/updated this run)")
            else:
                print("  Warning: No hourly data retrieved for any month.")

    print("\nDone.")


if __name__ == "__main__":
    asyncio.run(main())
