import asyncio
import logging
from dataclasses import dataclass, field

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import Command, CommandObject
from aiogram.types import (
    BotCommand,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

from app import store
from app.config import get_settings
from app.graph import run_analysis
from app.models import LocationInput

router = Router()

logger = logging.getLogger(__name__)

HELP = (
    "Analizador de Carga de Camión\n\n"
    "1. Enviá una o más capturas de la oferta de carga.\n"
    "2. Compartí tu ubicación cuando el bot la pida (se pide en cada análisis).\n\n"
    "El consumo se calcula con un rendimiento fijo de 5 MPG.\n"
    "Rates por milla: /setrates 2.50 2.25 2.00 (verde, amarillo, rojo)\n"
    "Costo operativo: /setcost 1.20 (USD por milla)\n"
    "Comandos: /location, /setrates, /setcost, /reset, /reset all"
)

LOCATION_KEYBOARD = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text="📍 Compartir ubicación", request_location=True)]],
    resize_keyboard=True,
    one_time_keyboard=True,
)

LOCATION_PROMPT = (
    "📍 ¿Dónde estás ahora?\n"
    "Tocá «Compartir ubicación» o escribí: /location Ciudad, ST (ej: /location Dallas, TX)"
)

PRICE_USAGE = "Uso: /setrates 2.50 2.25 2.00 (verde, amarillo, rojo, en USD por milla)"


@dataclass
class ChatSession:
    location: LocationInput | None = None
    images: list[bytes] = field(default_factory=list)
    mime_types: list[str] = field(default_factory=list)
    location_fresh: bool = False
    awaiting_location: bool = False


SESSIONS: dict[int, ChatSession] = {}


def _session(message: Message) -> ChatSession:
    chat_id = message.chat.id
    session = SESSIONS.get(chat_id)
    if session is None:
        session = ChatSession()
        SESSIONS[chat_id] = session
    return session


def _allowed(message: Message) -> bool:
    allowed = get_settings().allowed_telegram_users
    return not allowed or (message.from_user is not None and message.from_user.id in allowed)


router.message.filter(_allowed)


def _chunks(text: str, size: int = 4000) -> list[str]:
    return [text[index : index + size] for index in range(0, len(text), size)] or [text]


def _rates(values: tuple[float, float, float]) -> str:
    return " / ".join(f"{value:.2f}" for value in values)


def _default_rates() -> tuple[float, float, float]:
    settings = get_settings()
    return (
        settings.green_rate,
        settings.yellow_rate,
        settings.red_rate,
    )


async def _request_location(message: Message, session: ChatSession) -> None:
    if session.awaiting_location:
        return
    session.awaiting_location = True
    await message.answer(LOCATION_PROMPT, reply_markup=LOCATION_KEYBOARD)


async def _run_and_reply(message: Message, bot: Bot, session: ChatSession) -> None:
    logger.info("telegram: starting analysis for chat %s", message.chat.id)
    await bot.send_chat_action(message.chat.id, "typing")
    try:
        state = await run_analysis(
            interface="telegram",
            images=list(session.images),
            image_mime_types=list(session.mime_types),
            current_location=session.location or LocationInput(),
            price_rates=store.get_price_rates(),
            fixed_cost_per_mile=store.get_fixed_cost_per_mile(),
        )
    except Exception as exc:  # provider or graph failure
        logger.exception("Telegram analysis failed for chat %s", message.chat.id)
        await message.answer(f"Fallo el análisis: {exc}")
        return
    finally:
        session.images.clear()
        session.mime_types.clear()
        session.location = None
        session.location_fresh = False
        session.awaiting_location = False

    if state.get("error"):
        logger.warning("telegram: analysis stopped: %s", state["error"])
        await message.answer(f"El análisis se detuvo: {state['error']}")
        return

    text = state.get("output") or "No se produjo ninguna salida."
    for chunk in _chunks(str(text)):
        await message.answer(chunk)
    logger.info("telegram: reply sent to chat %s", message.chat.id)


async def _maybe_run(message: Message, bot: Bot, session: ChatSession) -> None:
    logger.info(
        "telegram: chat=%s session: images=%d location_fresh=%s",
        message.chat.id,
        len(session.images),
        session.location_fresh,
    )
    if not session.images:
        await message.answer("Primero enviá una captura de pantalla de la oferta de carga.")
        return
    if not session.location_fresh or session.location is None:
        await _request_location(message, session)
        return
    await _run_and_reply(message, bot, session)


@router.message(Command("start", "help"))
async def cmd_start(message: Message) -> None:
    await message.answer(HELP)


@router.message(Command("reset"))
async def cmd_reset(message: Message, command: CommandObject) -> None:
    session = _session(message)
    session.images.clear()
    session.mime_types.clear()
    session.location = None
    session.location_fresh = False
    session.awaiting_location = False
    if (command.args or "").strip().lower() == "all":
        session.location = None
        session.location_fresh = False
        session.awaiting_location = False
        await message.answer(
            "Sesión borrada.",
            reply_markup=ReplyKeyboardRemove(),
        )
        return
    await message.answer(
        "Capturas pendientes borradas.",
        reply_markup=ReplyKeyboardRemove(),
    )


@router.message(Command("location"))
async def cmd_location(message: Message, command: CommandObject, bot: Bot) -> None:
    text = (command.args or "").strip()
    session = _session(message)
    if not text:
        session.awaiting_location = False
        await _request_location(message, session)
        return
    session.location = LocationInput(text=text)
    session.location_fresh = True
    session.awaiting_location = False
    await message.answer(
        f"Ubicación establecida en {text}.",
        reply_markup=ReplyKeyboardRemove(),
    )
    await _maybe_run(message, bot, session)


@router.message(F.location)
async def on_location(message: Message, bot: Bot) -> None:
    location = message.location
    if location is None:
        return
    session = _session(message)
    session.location = LocationInput(lat=location.latitude, lon=location.longitude)
    session.location_fresh = True
    session.awaiting_location = False
    await message.answer("Ubicación recibida.", reply_markup=ReplyKeyboardRemove())
    await _maybe_run(message, bot, session)


@router.message(F.photo)
async def on_photo(message: Message, bot: Bot) -> None:
    settings = get_settings()
    session = _session(message)
    photo = message.photo[-1]
    buffer = await bot.download(photo.file_id)
    if buffer is None:
        await message.answer("No se pudo descargar la captura.")
        return
    session.images.append(buffer.getvalue())
    session.mime_types.append("image/jpeg")
    if len(session.images) > settings.max_images_per_analysis:
        session.images = session.images[-settings.max_images_per_analysis :]
        session.mime_types = session.mime_types[-settings.max_images_per_analysis :]

    await _maybe_run(message, bot, session)


@router.message(F.document)
async def on_document(message: Message, bot: Bot) -> None:
    document = message.document
    if document is None or not (document.mime_type or "").startswith("image/"):
        await message.answer("Enviá un archivo de imagen o una captura.")
        return
    settings = get_settings()
    session = _session(message)
    buffer = await bot.download(document.file_id)
    if buffer is None:
        await message.answer("No se pudo descargar el archivo.")
        return
    session.images.append(buffer.getvalue())
    session.mime_types.append(document.mime_type or "image/jpeg")
    if len(session.images) > settings.max_images_per_analysis:
        session.images = session.images[-settings.max_images_per_analysis :]
        session.mime_types = session.mime_types[-settings.max_images_per_analysis :]

    await _maybe_run(message, bot, session)


@router.message(F.text)
async def on_text(message: Message, bot: Bot) -> None:
    text = (message.text or "").strip()
    if not text:
        return
    if text.startswith("/"):
        await message.answer("Comando desconocido. Enviá /help para ver los comandos disponibles.")
        return
    session = _session(message)
    session.location = LocationInput(text=text)
    session.location_fresh = True
    session.awaiting_location = False
    await message.answer(
        f"Ubicación establecida en {text}.",
        reply_markup=ReplyKeyboardRemove(),
    )
    await _maybe_run(message, bot, session)


@router.message(Command("setrates", "setprices"))
async def cmd_setrates(message: Message, command: CommandObject) -> None:
    args = (command.args or "").strip()
    if not args:
        configured = store.get_price_rates()
        values = configured or _default_rates()
        source = "configurados" if configured else "default del .env"
        await message.answer(
            f"Rates actuales ({source}): {_rates(values)} USD/mi\n"
            f"{PRICE_USAGE}"
        )
        return
    if args.lower() == "reset":
        store.set_price_rates(None)
        await message.answer(f"Rates restaurados al .env: {_rates(_default_rates())} USD/mi")
        return
    parts = args.replace(",", " ").split()
    if len(parts) != 3:
        await message.answer(PRICE_USAGE)
        return
    try:
        values = tuple(float(part) for part in parts)
    except ValueError:
        await message.answer(PRICE_USAGE)
        return
    if any(value <= 0 for value in values):
        await message.answer("Los rates deben ser mayores a cero.")
        return
    if not values[0] > values[1] > values[2]:
        await message.answer("El orden es verde > amarillo > rojo. Ejemplo: 2.50 2.25 2.00")
        return
    if values[2] < 1.0:
        await message.answer(
            "El rate rojo no puede ser menor a 1.0: sería vender por debajo del costo."
        )
        return
    store.set_price_rates((values[0], values[1], values[2]))
    await message.answer(
        f"Rates guardados: {_rates((values[0], values[1], values[2]))} USD/mi. "
        "El precio final es rate × millas totales + extras."
    )


@router.message(Command("setcost"))
async def cmd_setcost(message: Message, command: CommandObject) -> None:
    args = (command.args or "").strip()
    if not args:
        configured = store.get_fixed_cost_per_mile()
        value = get_settings().fixed_cost_per_mile if configured is None else configured
        source = "configurado" if configured is not None else "default del .env"
        await message.answer(f"Costo operativo: ${value:g}/mi ({source}).\nUso: /setcost 1.20")
        return
    if args.lower() == "reset":
        store.set_fixed_cost_per_mile(None)
        await message.answer(
            f"Costo operativo restaurado al .env: ${get_settings().fixed_cost_per_mile:g}/mi."
        )
        return
    try:
        value = float(args.replace(",", "."))
    except ValueError:
        await message.answer("Uso: /setcost 1.20")
        return
    if value < 0:
        await message.answer("El costo no puede ser negativo.")
        return
    store.set_fixed_cost_per_mile(value)
    await message.answer(
        f"Costo operativo: ${value:g}/mi. Se suma al diésel para el piso de costo."
    )


async def _poll() -> None:
    settings = get_settings()
    if not settings.telegram_bot_token:
        raise SystemExit("TELEGRAM_BOT_TOKEN no está configurado.")
    bot = Bot(token=settings.telegram_bot_token, default=DefaultBotProperties(parse_mode=None))
    dispatcher = Dispatcher()
    dispatcher.include_router(router)
    await bot.set_my_commands(
        [
            BotCommand(command="location", description="Establecer la ubicación actual"),
            BotCommand(command="setrates", description="Rates por milla (verde, amarillo, rojo)"),
            BotCommand(command="setcost", description="Costo operativo por milla"),
            BotCommand(command="reset", description="Limpiar capturas pendientes"),
            BotCommand(command="help", description="Mostrar cómo usar el bot"),
        ]
    )
    await dispatcher.start_polling(bot)


def run() -> None:
    asyncio.run(_poll())
