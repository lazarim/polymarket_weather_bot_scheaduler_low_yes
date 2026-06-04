# Polymarket Weather Bot & Scheduler

This repository contains a suite of Python scripts designed to automate betting, monitor positions, and manage a Telegram-based bot interface for Polymarket, specifically focused on temperature markets.

## Scripts Overview

*   **`bot_principal.py`**
    The main entry point for the Telegram bot. It listens for commands like `/start`, `/check_positions`, and `/close_positions` so you can manually interact with the bot. Upon startup, it also automatically launches the background scheduler (`main_scheduler.py`).

*   **`main_scheduler.py`**
    A time-based task manager using the `schedule` library. It is responsible for continuously running specific bot activities at scheduled times of the day in the background (e.g., executing the daily temperature betting bot at 22:00).

*   **`bot_temperatura_NO_Kelly.py`**
    The core automated betting strategy script. Its logic involves:
    1.  Searching Polymarket for "Seoul" temperature markets occurring the next day.
    2.  Fetching the latest weather forecast from the AccuWeather API.
    3.  Calculating the statistical probability of the temperature falling within the market's specific range (incorporating a standard deviation).
    4.  Discovering profitable markets with an edge.
    5.  Applying the Kelly Criterion for position sizing to automatically place "NO" bets using the Polymarket CLOB API.

*   **`check_positions.py`**
    A utility script that queries the Polymarket API (`data-api.polymarket.com`) to retrieve all currently active positions for your wallet. It outputs a formatted report showing metrics like P/L percentage (%) and P/L USD to your console and pushes an update to Telegram.

*   **`close_positions_above.py`**
    An automated risk-management and profit-taking utility. It scans your currently active Polymarket positions and issues automated "SELL" limit orders (via the CLOB API) for any positions that exceed a defined Profit/Loss threshold (e.g., automatically cashing out if PNL > 5%).

*   **`markets_NO.json`**
    A JSON configuration file containing parameters used by the betting scripts, such as bankroll settings, API locations, standard deviation (`std_dev`), and Kelly multipliers.

## Setup & Configuration

This project relies on environment variables for sensitive authentication. You must provide a `keys.env` file in the same directory as the scripts containing your tokens:

*   **Telegram Setup:** `TELEGRAM_TOKEN`, `TELEGRAM_CHATID`
*   **Polymarket Auth:** `PRIVATE_KEY_POLY`, `FUNDER_ADDRESS`
*   **Weather Setup:** `ACCUWEATHER_API_KEY`

## Getting Started

To initialize the bot, open your terminal and run the principal controller script:
```bash
python bot_principal.py
```
This single command fires up the Telegram listener and initiates the background scheduler. You can then manage the bot from your Telegram app natively.
