# Georgia Power Energy Dashboard

A self-hosted Flask dashboard for visualizing your Georgia Power (Southern Company) electricity usage. Pull daily and hourly data from your account, then explore usage patterns, costs, weather correlations, and efficiency insights across five detailed views.

![Overview](screenshots/overview.png)

---

## Features

- **Overview** — Monthly KPIs, bill projection, efficiency score, and 30-day usage + cost trend
- **Usage** — Timeline charts, hour-of-day profile, day-of-week analysis, seasonal comparisons, peak distribution, and calendar heatmap
- **Costs** — Monthly trends, year-over-year comparison, rate analysis, cumulative cost, and cost-by-hour breakdown
- **Weather** — Temperature vs. usage scatter, temperature-band analysis, monthly overlay, and comfort-zone detection
- **Insights** — Efficiency scoring across components, savings recommendations, baseload analysis, and anomaly detection

Mobile-responsive layout with a custom color palette tuned for readability.

---

## Prerequisites

- Python 3.10 or later
- A Georgia Power / Southern Company online account

---

## Setup

**1. Clone the repository**

```bash
git clone https://github.com/V1vek98/georgia-power-data.git
cd georgia-power-data
```

**2. Install dependencies**

```bash
pip install -r requirements.txt
```

**3. Configure your credentials**

```bash
cp .env.example .env
```

Open `.env` and fill in your Southern Company login:

```
SOUTHERN_CO_USERNAME=your_email@example.com
SOUTHERN_CO_PASSWORD=your_password_here
```

> `.env` is gitignored — your credentials will never be committed.

---

## Usage

**Step 1. Pull your usage data**

```bash
python pull_usage.py
```

Fetches up to ~40 months of daily data and hourly data from your account, writing CSVs to `output/`. Re-run any time to incrementally update — the script only fetches what it's missing.

**Step 2. Launch the dashboard**

```bash
python app.py
```

Open http://127.0.0.1:5000 in your browser.

---

## Dashboard Tour

### Overview

At-a-glance KPIs, projected monthly bill, efficiency score, and a 30-day usage + cost trend.

![Overview](screenshots/overview.png)

### Usage

Timeline, hour-of-day profile, day-of-week breakdown, and seasonal comparisons.

![Usage](screenshots/usage.png)

### Patterns

Dig into weekday vs. weekend behavior and peak-hour distribution.

![Patterns](screenshots/patterns.png)

### Hourly heatmaps

Spot high-usage hours at a glance across the full history.

![Hourly](screenshots/hourly.png)
![Hourly — all data](screenshots/hourly-all.png)

### Calendar heatmap

Quickly identify unusually high or low usage days.

![Calendar](screenshots/calendar.png)

### Costs

Month-over-month and year-over-year cost tracking, plus rate and cumulative-cost analysis.

![Costs](screenshots/costs.png)

### Weather correlation

See how temperature drives usage and discover your personal comfort zone.

![Weather](screenshots/weather.png)

### Insights

Efficiency scoring, savings recommendations, and anomaly detection.

![Insights](screenshots/insights.png)

### Mobile

The dashboard is fully responsive.

<p>
  <img src="screenshots/mobile-overview.png" width="45%" alt="Mobile overview">
  <img src="screenshots/mobile-costs.png" width="45%" alt="Mobile costs">
</p>

---

## Tech Stack

| Layer     | Tools                                                                                  |
| --------- | -------------------------------------------------------------------------------------- |
| Backend   | Flask, pandas, NumPy                                                                   |
| API       | [southern-company-api](https://pypi.org/project/southern-company-api/)                 |
| Frontend  | Vanilla JavaScript, [Chart.js 4.4](https://www.chartjs.org/), Inter + Roboto Mono fonts |
| Storage   | Local CSV files in `output/` (gitignored)                                              |

---

## Project Structure

```
georgia-power-data/
├── app.py               # Flask backend + data processing
├── pull_usage.py        # Fetches usage data from Southern Company API
├── templates/
│   └── dashboard.html   # Single-page dashboard (HTML + CSS + JS)
├── screenshots/         # Dashboard preview images used in this README
├── output/              # Your CSV data (gitignored)
├── requirements.txt
├── .env.example
├── .gitignore
└── README.md
```

---

## Notes

- All data stays on your local machine — nothing is sent to third parties.
- Hourly data is typically available ~48 hours after the fact, so the most recent two days will only show in the daily view.
- If your login has multiple accounts, each gets its own CSV in `output/`, and the dashboard picks up the first one automatically.
- This project is not affiliated with Southern Company or Georgia Power. It uses their public mobile-app API via the `southern-company-api` package.
