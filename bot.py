import asyncio
import logging
import os
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from html import escape

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from dotenv import load_dotenv

logger = logging.getLogger(__name__)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  ⚙️  Configuration
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
SERVICES = {
    "gel": "💅 Gel-Lak",
    "nails": "✨ Nails",
}
WORK_START_HOUR = 9
WORK_END_HOUR = 20
TIME_STEP_MINUTES = 30
BOOKING_ADVANCE_HOURS = 4
DB_PATH = "appointments.db"


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  📦  Models
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
@dataclass
class Booking:
    user_id: int
    username: str
    service: str
    booking_date: str
    booking_time: str


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  🗄️  Repository
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
class BookingRepository:
    def __init__(self, db_path: str) -> None:
        self._db_path = db_path

    def init(self) -> None:
        with sqlite3.connect(self._db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS bookings (
                    id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id      INTEGER NOT NULL,
                    username     TEXT,
                    service      TEXT NOT NULL,
                    booking_date TEXT NOT NULL,
                    booking_time TEXT NOT NULL,
                    created_at   TEXT NOT NULL,
                    reminded_24h INTEGER NOT NULL DEFAULT 0,
                    reminded_2h  INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(booking_date, booking_time)
                )
            """)

    # ── CREATE ──────────────────────────────────
    def create_booking(self, booking: Booking) -> bool:
        try:
            with sqlite3.connect(self._db_path) as conn:
                conn.execute(
                    """
                    INSERT INTO bookings
                        (user_id, username, service, booking_date, booking_time, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        booking.user_id,
                        booking.username,
                        booking.service,
                        booking.booking_date,
                        booking.booking_time,
                        datetime.now().isoformat(),
                    ),
                )
            return True
        except sqlite3.IntegrityError:
            return False

    # ── READ ────────────────────────────────────
    def get_user_bookings(self, user_id: int) -> list[tuple]:
        now = datetime.now()
        today = now.date().isoformat()
        now_time = now.strftime("%H:%M")
        with sqlite3.connect(self._db_path) as conn:
            return conn.execute(
                """
                SELECT booking_date, booking_time, service FROM bookings
                WHERE user_id = ?
                  AND (booking_date > ? OR (booking_date = ? AND booking_time > ?))
                ORDER BY booking_date, booking_time
                """,
                (user_id, today, today, now_time),
            ).fetchall()

    def get_user_history(self, user_id: int) -> list[tuple]:
        with sqlite3.connect(self._db_path) as conn:
            return conn.execute(
                """
                SELECT booking_date, booking_time, service FROM bookings
                WHERE user_id = ?
                ORDER BY booking_date DESC, booking_time DESC
                """,
                (user_id,),
            ).fetchall()

    def get_user_bookings_with_ids(self, user_id: int) -> list[tuple]:
        now = datetime.now()
        today = now.date().isoformat()
        now_time = now.strftime("%H:%M")
        with sqlite3.connect(self._db_path) as conn:
            return conn.execute(
                """
                SELECT id, booking_date, booking_time, service FROM bookings
                WHERE user_id = ?
                  AND (booking_date > ? OR (booking_date = ? AND booking_time > ?))
                ORDER BY booking_date, booking_time
                """,
                (user_id, today, today, now_time),
            ).fetchall()

    def get_booking_by_id(self, booking_id: int, user_id: int) -> tuple | None:
        with sqlite3.connect(self._db_path) as conn:
            return conn.execute(
                "SELECT id, booking_date, booking_time, service FROM bookings WHERE id = ? AND user_id = ?",
                (booking_id, user_id),
            ).fetchone()

    def get_booked_times(self, booking_date: str) -> list[str]:
        with sqlite3.connect(self._db_path) as conn:
            rows = conn.execute(
                "SELECT booking_time FROM bookings WHERE booking_date = ?",
                (booking_date,),
            ).fetchall()
        return [r[0] for r in rows]

    def has_future_booking(self, user_id: int) -> bool:
        today = date.today().isoformat()
        now_time = datetime.now().strftime("%H:%M")
        with sqlite3.connect(self._db_path) as conn:
            row = conn.execute(
                """
                SELECT 1 FROM bookings
                WHERE user_id = ?
                  AND (booking_date > ? OR (booking_date = ? AND booking_time > ?))
                LIMIT 1
                """,
                (user_id, today, today, now_time),
            ).fetchone()
        return row is not None

    def get_upcoming_for_reminders(self) -> tuple[list, list]:
        now = datetime.now()
        w24s = (now + timedelta(hours=23, minutes=30)
                ).strftime("%Y-%m-%d %H:%M")
        w24e = (now + timedelta(hours=24, minutes=30)
                ).strftime("%Y-%m-%d %H:%M")
        w2s = (now + timedelta(hours=1, minutes=30)).strftime("%Y-%m-%d %H:%M")
        w2e = (now + timedelta(hours=2, minutes=30)).strftime("%Y-%m-%d %H:%M")
        with sqlite3.connect(self._db_path) as conn:
            remind_24h = conn.execute(
                """
                SELECT id, user_id, service, booking_date, booking_time FROM bookings
                WHERE reminded_24h = 0
                  AND (booking_date || ' ' || booking_time) BETWEEN ? AND ?
                """,
                (w24s, w24e),
            ).fetchall()
            remind_2h = conn.execute(
                """
                SELECT id, user_id, service, booking_date, booking_time FROM bookings
                WHERE reminded_2h = 0
                  AND (booking_date || ' ' || booking_time) BETWEEN ? AND ?
                """,
                (w2s, w2e),
            ).fetchall()
        return remind_24h, remind_2h

    def mark_reminded(self, booking_id: int, column: str) -> None:
        allowed_columns = {"reminded_24h", "reminded_2h"}
        if column not in allowed_columns:
            raise ValueError(f"Unsupported reminder column: {column}")
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                "UPDATE bookings SET {column} = 1 WHERE id = ?".format(
                    column=column),
                (booking_id,),
            )

    # ── DELETE ──────────────────────────────────
    def delete_booking(self, booking_id: int, user_id: int) -> bool:
        with sqlite3.connect(self._db_path) as conn:
            cursor = conn.execute(
                "DELETE FROM bookings WHERE id = ? AND user_id = ?",
                (booking_id, user_id),
            )
        return cursor.rowcount > 0

    # ── UPDATE (reschedule) ─────────────────────────
    def reschedule_booking(
        self, booking_id: int, user_id: int, new_date: str, new_time: str
    ) -> bool:
        try:
            with sqlite3.connect(self._db_path) as conn:
                cursor = conn.execute(
                    """
                    UPDATE bookings
                    SET booking_date = ?, booking_time = ?, reminded_24h = 0, reminded_2h = 0
                    WHERE id = ? AND user_id = ?
                    """,
                    (new_date, new_time, booking_id, user_id),
                )
            return cursor.rowcount > 0
        except sqlite3.IntegrityError:
            return False


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  🔄  FSM States
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
class BookingForm(StatesGroup):
    choosing_service = State()
    entering_date = State()
    choosing_time = State()
    confirming = State()


class RescheduleForm(StatesGroup):
    choosing_booking = State()
    entering_date = State()
    choosing_time = State()
    confirming = State()


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  ⌨️  Keyboards
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
def main_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📝 Book")],
            [KeyboardButton(text="📋 My Bookings"),
             KeyboardButton(text="🕓 Booking History")],
            [
                KeyboardButton(text="✏️ Reschedule Booking"),
                KeyboardButton(text="🗑 Cancel Booking"),
            ],
        ],
        resize_keyboard=True,
    )


def service_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for key, label in SERVICES.items():
        builder.button(text=label, callback_data=f"service:{key}")
    builder.adjust(1)
    return builder.as_markup()


def time_slots_keyboard(
    booking_date: str, booked: list[str]
) -> tuple[InlineKeyboardMarkup, int]:
    builder = InlineKeyboardBuilder()
    now = datetime.now()
    min_dt = now + timedelta(hours=BOOKING_ADVANCE_HOURS)
    current = datetime.strptime(
        f"{booking_date} {WORK_START_HOUR:02d}:00", "%Y-%m-%d %H:%M"
    )
    end = datetime.strptime(
        f"{booking_date} {WORK_END_HOUR:02d}:00", "%Y-%m-%d %H:%M")
    slots = 0
    while current <= end:
        t_str = current.strftime("%H:%M")
        if t_str not in booked and current >= min_dt:
            builder.button(text=f"🕐 {t_str}",
                           callback_data=f"timeslot:{t_str}")
            slots += 1
        current += timedelta(minutes=TIME_STEP_MINUTES)
    builder.button(text="↩️ Back", callback_data="timeslot:back")
    builder.adjust(3)
    return builder.as_markup(), slots


def confirm_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Confirm", callback_data="confirm:yes")
    builder.button(text="❌ Cancel", callback_data="confirm:no")
    builder.adjust(2)
    return builder.as_markup()


def cancel_action_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="🚫 Cancel", callback_data="action:cancel")
    builder.adjust(1)
    return builder.as_markup()


def bookings_list_keyboard(rows: list[tuple], cb_prefix: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for booking_id, booking_date, booking_time, service in rows:
        builder.button(
            text=f"📅 {booking_date}  {booking_time} — {service}",
            callback_data=f"{cb_prefix}:{booking_id}",
        )
    builder.button(text="↩️ Back", callback_data=f"{cb_prefix}:back")
    builder.adjust(1)
    return builder.as_markup()


def cancel_confirm_keyboard(booking_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(
        text="✅ Yes, Cancel", callback_data=f"cancel_confirm:{booking_id}:yes"
    )
    builder.button(text="↩️ No, Back",
                   callback_data=f"cancel_confirm:{booking_id}:no")
    builder.adjust(2)
    return builder.as_markup()


def reschedule_confirm_keyboard(booking_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(
        text="✅ Reschedule", callback_data=f"reschedule_confirm:{booking_id}:yes"
    )
    builder.button(
        text="↩️ Cancel", callback_data=f"reschedule_confirm:{booking_id}:no"
    )
    builder.adjust(2)
    return builder.as_markup()


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  🛠️  Helper Functions
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
def is_valid_date(value: str) -> bool:
    try:
        return datetime.strptime(value, "%Y-%m-%d").date() >= date.today()
    except ValueError:
        return False


def build_ics_content(booking: Booking) -> str:
    start_dt = datetime.strptime(
        f"{booking.booking_date} {booking.booking_time}", "%Y-%m-%d %H:%M"
    )
    end_dt = start_dt + timedelta(hours=1)
    uid = f"{booking.user_id}-{booking.booking_date}-{booking.booking_time}".replace(
        ":", ""
    )
    return "\n".join(
        [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//Nail Booking Bot//RU",
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTAMP:{datetime.utcnow().strftime('%Y%m%dT%H%M%SZ')}",
            f"DTSTART:{start_dt.strftime('%Y%m%dT%H%M%S')}",
            f"DTEND:{end_dt.strftime('%Y%m%dT%H%M%S')}",
            f"SUMMARY:Manicure — {booking.service}",
            "DESCRIPTION:Booking through Telegram bot",
            "END:VEVENT",
            "END:VCALENDAR",
        ]
    )


def booking_summary_text(service: str, booking_date: str, booking_time: str) -> str:
    return (
        "╔══════════════════════╗\n"
        "   💅 <b>Booking Details</b>\n"
        "╚══════════════════════╝\n\n"
        f"🧴 <b>Service:</b>  {service}\n"
        f"📅 <b>Date:</b>    {booking_date}\n"
        f"🕐 <b>Time:</b>   {booking_time}"
    )


def is_future_slot(booking_date: str, booking_time: str) -> bool:
    slot_dt = datetime.strptime(
        f"{booking_date} {booking_time}", "%Y-%m-%d %H:%M")
    return slot_dt > datetime.now()


def format_client_html(user_id: int, username: str) -> str:
    if username:
        return f"@{escape(username)}"
    return f"<a href='tg://user?id={user_id}'>Client</a>"


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  🔔  Notifications to Owner
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
async def notify_owner_new(bot: Bot, owner_chat_id: int, booking: Booking) -> None:
    client = format_client_html(booking.user_id, booking.username)
    await bot.send_message(
        owner_chat_id,
        f"🔔 <b>New Booking!</b>\n\n"
        f"👤 <b>Client:</b>  {client}\n"
        f"🧴 <b>Service:</b>  {booking.service}\n"
        f"📅 <b>Date:</b>    {booking.booking_date}\n"
        f"🕐 <b>Time:</b>   {booking.booking_time}",
        parse_mode="HTML",
    )
    ics_data = build_ics_content(booking).encode("utf-8")
    file_name = (
        f"booking_{booking.booking_date}_{booking.booking_time.replace(':', '-')}.ics"
    )
    await bot.send_document(
        owner_chat_id,
        document=BufferedInputFile(ics_data, filename=file_name),
        caption="📆 Add booking to your calendar.",
    )


async def notify_owner_cancelled(
    bot: Bot,
    owner_chat_id: int,
    user_id: int,
    username: str,
    booking_date: str,
    booking_time: str,
    service: str,
) -> None:
    client = format_client_html(user_id, username)
    await bot.send_message(
        owner_chat_id,
        f"🚫 <b>Booking cancelled by client!</b>\n\n"
        f"👤 <b>Client:</b>  {client}\n"
        f"🧴 <b>Service:</b>  {service}\n"
        f"📅 <b>Date:</b>    {booking_date}\n"
        f"🕐 <b>Time:</b>   {booking_time}\n\n"
        "🕳 This time is now free.",
        parse_mode="HTML",
    )


async def notify_owner_rescheduled(
    bot: Bot,
    owner_chat_id: int,
    user_id: int,
    username: str,
    service: str,
    old_date: str,
    old_time: str,
    new_date: str,
    new_time: str,
) -> None:
    client = format_client_html(user_id, username)
    await bot.send_message(
        owner_chat_id,
        f"✏️ <b>Booking rescheduled!</b>\n\n"
        f"👤 <b>Client:</b>  {client}\n"
        f"🧴 <b>Service:</b>  {service}\n\n"
        f"📅 <b>Was:</b>  {old_date}  {old_time}\n"
        f"📅 <b>Now:</b> {new_date}  {new_time}",
        parse_mode="HTML",
    )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  ⏰  Reminders
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
async def send_reminders(bot: Bot, repo: BookingRepository) -> None:
    remind_24h, remind_2h = repo.get_upcoming_for_reminders()

    for booking_id, user_id, service, booking_date, booking_time in remind_24h:
        try:
            await bot.send_message(
                user_id,
                f"🔔 <b>Reminder!</b>\n\n"
                f"Tomorrow you have a booking 💅\n\n"
                f"🧴 <b>Service:</b> {service}\n"
                f"📅 <b>Date:</b>   {booking_date}\n"
                f"🕐 <b>Time:</b>  {booking_time}\n\n"
                "We'll see you! 🌸",
                parse_mode="HTML",
            )
            repo.mark_reminded(booking_id, "reminded_24h")
        except Exception:
            logger.exception(
                "Failed to send 24h reminder for booking_id=%s", booking_id
            )

    for booking_id, user_id, service, booking_date, booking_time in remind_2h:
        try:
            await bot.send_message(
                user_id,
                f"⏰ <b>Soon your booking!</b>\n\n"
                f"Only a few minutes left 💅\n\n"
                f"🧴 <b>Service:</b> {service}\n"
                f"📅 <b>Date:</b>   {booking_date}\n"
                f"🕐 <b>Time:</b>  {booking_time}\n\n"
                "See you soon! 🌸",
                parse_mode="HTML",
            )
            repo.mark_reminded(booking_id, "reminded_2h")
        except Exception:
            logger.exception(
                "Failed to send 2h reminder for booking_id=%s", booking_id)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  📡  Handlers
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
def register_handlers(
    dp: Dispatcher, repo: BookingRepository, bot: Bot, owner_chat_id: int
) -> None:
    # ════════════════════════════════════════════
    #  START / CANCEL
    # ════════════════════════════════════════════
    @dp.message(CommandStart())
    async def start_command(message: Message, state: FSMContext) -> None:
        await state.clear()
        name = escape(message.from_user.first_name or "friend")
        await message.answer(
            f"👋 Hello, <b>{name}</b>!\n\n"
            "I'm a bot for booking a manicure 💅\n"
            "Choose the action below 👇",
            reply_markup=main_keyboard(),
            parse_mode="HTML",
        )

    @dp.message(Command("cancel"))
    async def cancel_command(message: Message, state: FSMContext) -> None:
        await state.clear()
        await message.answer("🚫 Action cancelled.", reply_markup=main_keyboard())

    @dp.callback_query(F.data == "action:cancel")
    async def cancel_action(callback: CallbackQuery, state: FSMContext) -> None:
        await state.clear()
        await callback.message.edit_text("🚫 Action cancelled.")
        await callback.answer("Cancelled")

    # ════════════════════════════════════════════
    #  📝 New Booking
    # ════════════════════════════════════════════
    @dp.message(F.text == "📝 Book")
    async def start_booking(message: Message, state: FSMContext) -> None:
        if repo.has_future_booking(message.from_user.id):
            await message.answer(
                "⚠️ <b>You already have an active booking!</b>\n\n"
                "First cancel or reschedule the existing booking.",
                reply_markup=main_keyboard(),
                parse_mode="HTML",
            )
            return
        await state.set_state(BookingForm.choosing_service)
        await message.answer(
            "🧴 <b>Step 1 of 3 — Choose a service:</b>",
            reply_markup=service_keyboard(),
            parse_mode="HTML",
        )

    @dp.callback_query(BookingForm.choosing_service, F.data.startswith("service:"))
    async def choose_service(callback: CallbackQuery, state: FSMContext) -> None:
        key = callback.data.split(":")[1]
        service_label = SERVICES.get(key)
        if not service_label:
            await callback.answer("❗ Unknown service.", show_alert=True)
            return
        await state.update_data(service=service_label)
        await state.set_state(BookingForm.entering_date)
        await callback.message.edit_text(
            f"✅ Service: <b>{service_label}</b>\n\n"
            "📅 <b>Step 2 of 3 — Enter the booking date</b>\n"
            "Format: <code>YYYY-MM-DD</code>  Example: <code>2026-04-20</code>",
            reply_markup=cancel_action_keyboard(),
            parse_mode="HTML",
        )
        await callback.answer()

    @dp.message(BookingForm.entering_date)
    async def enter_date_booking(message: Message, state: FSMContext) -> None:
        input_date = (message.text or "").strip()
        if not is_valid_date(input_date):
            await message.answer(
                "⚠️ Invalid date! Format: <code>YYYY-MM-DD</code>, not earlier than today.",
                parse_mode="HTML",
            )
            return
        booked = repo.get_booked_times(input_date)
        keyboard, slots = time_slots_keyboard(input_date, booked)
        if slots == 0:
            await message.answer(
                f"😔 There are no free slots on <b>{input_date}</b>. Try another date.",
                parse_mode="HTML",
            )
            return
        await state.update_data(booking_date=input_date)
        await state.set_state(BookingForm.choosing_time)
        await message.answer(
            f"✅ Date: <b>{input_date}</b>\n\n"
            "🕐 <b>Step 3 of 3 — Choose a free time:</b>",
            reply_markup=keyboard,
            parse_mode="HTML",
        )

    @dp.callback_query(BookingForm.choosing_time, F.data.startswith("timeslot:"))
    async def choose_time_booking(callback: CallbackQuery, state: FSMContext) -> None:
        value = callback.data.split(":", 1)[1]
        if value == "back":
            await state.set_state(BookingForm.entering_date)
            await callback.message.edit_text(
                "📅 <b>Enter the booking date</b>\nFormat: <code>YYYY-MM-DD</code>",
                reply_markup=cancel_action_keyboard(),
                parse_mode="HTML",
            )
            await callback.answer()
            return
        data = await state.get_data()
        await state.update_data(booking_time=value)
        await state.set_state(BookingForm.confirming)
        await callback.message.edit_text(
            "🔍 <b>Check the data before confirmation:</b>\n\n"
            f"{booking_summary_text(data['service'], data['booking_date'], value)}\n\nIs everything correct?",
            reply_markup=confirm_keyboard(),
            parse_mode="HTML",
        )
        await callback.answer()

    @dp.callback_query(BookingForm.confirming, F.data.startswith("confirm:"))
    async def handle_confirmation(callback: CallbackQuery, state: FSMContext) -> None:
        action = callback.data.split(":")[1]
        if action == "no":
            await state.clear()
            await callback.message.edit_text(
                "🚫 Booking cancelled. Come back when you're ready! 😊"
            )
            await callback.answer("Cancelled")
            return
        data = await state.get_data()
        booking = Booking(
            user_id=callback.from_user.id,
            username=callback.from_user.username or "",
            service=data["service"],
            booking_date=data["booking_date"],
            booking_time=data["booking_time"],
        )
        if not repo.create_booking(booking):
            await callback.message.edit_text(
                "⛔️ <b>This time is already taken!</b>\nPlease choose another.",
                parse_mode="HTML",
            )
            await callback.answer("Time taken", show_alert=True)
            await state.clear()
            return
        ics_data = build_ics_content(booking).encode("utf-8")
        file_name = f"booking_{booking.booking_date}_{booking.booking_time.replace(':', '-')}.ics"
        await callback.message.edit_text(
            f"🎉 <b>Booking confirmed!</b>\n\n"
            f"{booking_summary_text(booking.service, booking.booking_date, booking.booking_time)}\n\n"
            "We'll see you! 💅✨",
            parse_mode="HTML",
        )
        await callback.message.answer_document(
            document=BufferedInputFile(ics_data, filename=file_name),
            caption="📆 Save the event to your calendar!",
        )
        await notify_owner_new(bot, owner_chat_id, booking)
        await callback.answer("✅ Done!")
        await state.clear()

    # ════════════════════════════════════════════
    #  📋 My Bookings
    # ════════════════════════════════════════════
    @dp.message(F.text == "📋 My Bookings")
    async def my_bookings(message: Message) -> None:
        rows = repo.get_user_bookings(message.from_user.id)
        if not rows:
            await message.answer(
                "📭 <b>You don't have any active bookings.</b>\n"
                "Press «📝 Book» to create the first one!",
                reply_markup=main_keyboard(),
                parse_mode="HTML",
            )
            return
        lines = ["📋 <b>Your active bookings:</b>\n"]
        for i, (booking_date, booking_time, service) in enumerate(rows, 1):
            lines.append(
                f"{i}. 📅 <b>{booking_date}</b>  🕐 {booking_time}  — {service}"
            )
        await message.answer(
            "\n".join(lines), reply_markup=main_keyboard(), parse_mode="HTML"
        )

    # ════════════════════════════════════════════
    #  🕓 History
    # ════════════════════════════════════════════
    @dp.message(F.text == "🕓 Booking History")
    async def history(message: Message) -> None:
        rows = repo.get_user_history(message.from_user.id)
        if not rows:
            await message.answer(
                "📭 <b>History is empty.</b>\nBook your first visit!",
                reply_markup=main_keyboard(),
                parse_mode="HTML",
            )
            return
        future = [(d, t, s) for d, t, s in rows if is_future_slot(d, t)]
        past = [(d, t, s) for d, t, s in rows if not is_future_slot(d, t)]
        lines = ["🕓 <b>History of visits:</b>\n"]
        if future:
            lines.append("📌 <b>Upcoming:</b>")
            for d, t, s in future:
                lines.append(f"  📅 {d}  🕐 {t}  — {s}")
            lines.append("")
        if past:
            lines.append("✅ <b>Past:</b>")
            for d, t, s in past:
                lines.append(f"  📅 {d}  🕐 {t}  — {s}")
        await message.answer(
            "\n".join(lines), reply_markup=main_keyboard(), parse_mode="HTML"
        )

    # ════════════════════════════════════════════
    #  🗑 Cancel Booking
    # ════════════════════════════════════════════
    @dp.message(F.text == "🗑 Cancel Booking")
    async def cancel_booking_list(message: Message) -> None:
        rows = repo.get_user_bookings_with_ids(message.from_user.id)
        if not rows:
            await message.answer(
                "📭 <b>You don't have any active bookings.</b>",
                reply_markup=main_keyboard(),
                parse_mode="HTML",
            )
            return
        await message.answer(
            "🗑 <b>Choose the booking you want to cancel:</b>",
            reply_markup=bookings_list_keyboard(rows, "cancel_booking"),
            parse_mode="HTML",
        )

    @dp.callback_query(F.data.startswith("cancel_booking:"))
    async def cancel_booking_select(callback: CallbackQuery) -> None:
        value = callback.data.split(":")[1]
        if value == "back":
            await callback.message.edit_text("↩️ Come back if you need! 😊")
            await callback.answer()
            return
        row = repo.get_booking_by_id(int(value), callback.from_user.id)
        if not row:
            await callback.answer("❗ Booking not found.", show_alert=True)
            return
        _, booking_date, booking_time, service = row
        await callback.message.edit_text(
            f"⚠️ <b>Confirm the cancellation of the booking:</b>\n\n"
            f"{booking_summary_text(service, booking_date, booking_time)}\n\nAre you sure?",
            reply_markup=cancel_confirm_keyboard(int(value)),
            parse_mode="HTML",
        )
        await callback.answer()

    @dp.callback_query(F.data.startswith("cancel_confirm:"))
    async def cancel_booking_confirm(callback: CallbackQuery) -> None:
        parts = callback.data.split(":")
        booking_id = int(parts[1])
        action = parts[2]
        if action == "no":
            rows = repo.get_user_bookings_with_ids(callback.from_user.id)
            await callback.message.edit_text(
                "🗑 <b>Choose the booking you want to cancel:</b>",
                reply_markup=bookings_list_keyboard(rows, "cancel_booking"),
                parse_mode="HTML",
            )
            await callback.answer()
            return
        row = repo.get_booking_by_id(booking_id, callback.from_user.id)
        if not row:
            await callback.answer("❗ Booking does not exist.", show_alert=True)
            return
        _, booking_date, booking_time, service = row
        if repo.delete_booking(booking_id, callback.from_user.id):
            await callback.message.edit_text(
                f"✅ <b>Booking cancelled!</b>\n\n"
                f"{booking_summary_text(service, booking_date, booking_time)}\n\n"
                "We'll see you again! 🌸",
                parse_mode="HTML",
            )
            await notify_owner_cancelled(
                bot,
                owner_chat_id,
                callback.from_user.id,
                callback.from_user.username or "",
                booking_date,
                booking_time,
                service,
            )
        else:
            await callback.message.edit_text("⛔️ Failed to cancel. Try later.")
        await callback.answer()

    # ════════════════════════════════════════════
    #  ✏️ Reschedule Booking
    # ════════════════════════════════════════════
    @dp.message(F.text == "✏️ Reschedule Booking")
    async def reschedule_start(message: Message, state: FSMContext) -> None:
        rows = repo.get_user_bookings_with_ids(message.from_user.id)
        if not rows:
            await message.answer(
                "📭 <b>You don't have any active bookings.</b>",
                reply_markup=main_keyboard(),
                parse_mode="HTML",
            )
            return
        await state.set_state(RescheduleForm.choosing_booking)
        await message.answer(
            "✏️ <b>Choose the booking you want to reschedule:</b>",
            reply_markup=bookings_list_keyboard(rows, "reschedule_pick"),
            parse_mode="HTML",
        )

    @dp.callback_query(
        RescheduleForm.choosing_booking, F.data.startswith("reschedule_pick:")
    )
    async def reschedule_pick(callback: CallbackQuery, state: FSMContext) -> None:
        value = callback.data.split(":")[1]
        if value == "back":
            await state.clear()
            await callback.message.edit_text("↩️ Reschedule cancelled.")
            await callback.answer()
            return
        row = repo.get_booking_by_id(int(value), callback.from_user.id)
        if not row:
            await callback.answer("❗ Booking not found.", show_alert=True)
            return
        _, booking_date, booking_time, service = row
        await state.update_data(
            booking_id=int(value),
            old_date=booking_date,
            old_time=booking_time,
            service=service,
        )
        await state.set_state(RescheduleForm.entering_date)
        await callback.message.edit_text(
            f"✏️ Reschedule:\n{booking_summary_text(service, booking_date, booking_time)}\n\n"
            "📅 <b>Enter the new date:</b>\nFormat: <code>YYYY-MM-DD</code>",
            reply_markup=cancel_action_keyboard(),
            parse_mode="HTML",
        )
        await callback.answer()

    @dp.message(RescheduleForm.entering_date)
    async def reschedule_date(message: Message, state: FSMContext) -> None:
        input_date = (message.text or "").strip()
        if not is_valid_date(input_date):
            await message.answer(
                "⚠️ Invalid date! Format: <code>YYYY-MM-DD</code>",
                parse_mode="HTML",
            )
            return
        data = await state.get_data()
        booked = repo.get_booked_times(input_date)
        if input_date == data["old_date"] and data["old_time"] in booked:
            booked.remove(data["old_time"])
        keyboard, slots = time_slots_keyboard(input_date, booked)
        if slots == 0:
            await message.answer(
                f"😔 There are no free slots on <b>{input_date}</b>. Try another date.",
                parse_mode="HTML",
            )
            return
        await state.update_data(new_date=input_date)
        await state.set_state(RescheduleForm.choosing_time)
        await message.answer(
            f"✅ New date: <b>{input_date}</b>\n\n🕐 <b>Choose a new time:</b>",
            reply_markup=keyboard,
            parse_mode="HTML",
        )

    @dp.callback_query(RescheduleForm.choosing_time, F.data.startswith("timeslot:"))
    async def reschedule_time(callback: CallbackQuery, state: FSMContext) -> None:
        value = callback.data.split(":", 1)[1]
        if value == "back":
            await state.set_state(RescheduleForm.entering_date)
            await callback.message.edit_text(
                "📅 <b>Enter the new date:</b>\nFormat: <code>YYYY-MM-DD</code>",
                reply_markup=cancel_action_keyboard(),
                parse_mode="HTML",
            )
            await callback.answer()
            return
        data = await state.get_data()
        await state.update_data(new_time=value)
        await state.set_state(RescheduleForm.confirming)
        await callback.message.edit_text(
            f"🔍 <b>Confirm the reschedule:</b>\n\n"
            f"📅 <b>Was:</b>  {data['old_date']}  {data['old_time']}\n"
            f"📅 <b>Now:</b> {data['new_date']}  {value}\n\n"
            f"🧴 <b>Service:</b> {data['service']}",
            reply_markup=reschedule_confirm_keyboard(data["booking_id"]),
            parse_mode="HTML",
        )
        await callback.answer()

    @dp.callback_query(
        RescheduleForm.confirming, F.data.startswith("reschedule_confirm:")
    )
    async def reschedule_confirm(callback: CallbackQuery, state: FSMContext) -> None:
        parts = callback.data.split(":")
        booking_id = int(parts[1])
        action = parts[2]
        data = await state.get_data()
        if action == "no":
            await state.clear()
            await callback.message.edit_text("🚫 Reschedule cancelled.")
            await callback.answer()
            return
        success = repo.reschedule_booking(
            booking_id, callback.from_user.id, data["new_date"], data["new_time"]
        )
        if not success:
            await callback.message.edit_text(
                "⛔️ <b>This time is already taken!</b>\nChoose another slot.",
                parse_mode="HTML",
            )
            await callback.answer("Time taken", show_alert=True)
            await state.clear()
            return
        await callback.message.edit_text(
            f"✅ <b>Booking rescheduled!</b>\n\n"
            f"{booking_summary_text(data['service'], data['new_date'], data['new_time'])}\n\n"
            "See you soon! 🌸",
            parse_mode="HTML",
        )
        await notify_owner_rescheduled(
            bot,
            owner_chat_id,
            callback.from_user.id,
            callback.from_user.username or "",
            data["service"],
            data["old_date"],
            data["old_time"],
            data["new_date"],
            data["new_time"],
        )
        await callback.answer("✅ Rescheduled!")
        await state.clear()


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  🚀 START
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    load_dotenv()
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise RuntimeError("❌ BOT_TOKEN not found.")

    owner_chat_id_str = os.getenv("OWNER_CHAT_ID")
    if not owner_chat_id_str:
        raise RuntimeError("❌ OWNER_CHAT_ID not found.")
    owner_chat_id = int(owner_chat_id_str)

    repo = BookingRepository(DB_PATH)
    repo.init()

    bot = Bot(token=token)
    dp = Dispatcher(storage=MemoryStorage())
    register_handlers(dp, repo, bot, owner_chat_id)

    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        send_reminders,
        trigger="interval",
        minutes=10,
        args=[bot, repo],
    )
    scheduler.start()

    print("🤖 Bot started!")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
