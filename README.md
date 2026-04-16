# Telegram bot for manicure appointment booking

This bot automates client bookings and reminders:
- Select a service (e.g., `gel polish` or `extensions`)
- Choose a date and available time slot
- Confirm the booking and receive a `.ics` calendar file
- View active bookings and booking history
- Cancel or reschedule a booking
- Notify the master about new, canceled, or rescheduled bookings
- Automatic reminders to the client 24 hours and 2 hours before the visit

## Features

- **Slot exclusivity:** a time slot can be taken by only one client.
- **Single active booking:** a client may have only one upcoming booking at a time.
- **Working hours:** slots are generated between `09:00–20:00` with 30-minute steps.
- **Minimum lead time:** bookings must be made at least `4` hours in advance.
- **Reminders:** sent every 10 minutes within the `24h ±10min` and `2h ±10min` windows.

## Quick start

1. Create a bot via `@BotFather` and get the bot token.
2. Copy environment variables:

```bash
cp .env.example .env
```

3. Fill in `.env`:

```env
BOT_TOKEN=your_real_token
OWNER_CHAT_ID=your_telegram_chat_id
```

`OWNER_CHAT_ID` is the Telegram ID of the master who receives service notifications about bookings.

4. Install dependencies and run:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python bot.py
```

## Commands and buttons

### Commands
- `/start` — open the main menu
- `/cancel` — cancel the current step of the FSM flow

### Menu buttons
- `📝 Book`
- `📋 My bookings`
- `🕓 History`
- `✏️ Reschedule`
- `🗑 Cancel booking`

## Storage

- Data is stored in `appointments.db` (SQLite).
- The database stores bookings, creation times, and reminder flags.

## Important files

- `bot.py` — main bot logic (FSM, handlers, repository, reminders)
- `.env.example` — environment variables template
- `requirements.txt` — project dependencies
