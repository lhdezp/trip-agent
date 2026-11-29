import asyncio
import logging
import re
from dataclasses import dataclass, field

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import Command, CommandObject
from aiogram.types import BotCommand, Message

from app.config import get_settings
from app.graph import run_analysis
from app.models import LocationInput

router = Router()

logger = logging.getLogger(__name__)

HELP = (
    "Analizador de Carga de Camión\n\n"
    "1. Envía una o más capturas de pantalla de la oferta de carga.\n"
    "2. Envía el MPG de tu camión con /mpg 6.5\n"
    "3. Compartí tu ubicación actual con el botón de adjunto o enviá /location Dallas, TX\n\n"
    "Cuando tengas la captura, el MPG y la ubicación, el análisis se envía automáticamente.\n"
    "Comandos: /mpg <valor>, /location <ciudad, estado>, /reset"
)


@dataclass
class ChatSession:
    mpg: float | None = None
    location: LocationInput | None = None
    images: list[bytes] = field(default_factory=list)
    mime_types: list[str] = field(default_factory=list)


SESSIONS: dict[int, ChatSession] = {}


def _session(message: Message) -> ChatSession:
    return SESSIONS.setdefault(message.chat.id, ChatSession())


def _allowed(message: Message) -> bool:
    allowed = get_settings().allowed_telegram_users
    return not allowed or (message.from_user is not None and message.from_user.id in allowed)


router.message.filter(_allowed)


def _parse_mpg(text: str | None) -> float | None:
    if not text:
        return None
    match = re.search(r"(\d+(?:[.,]\d+)?)", text)
    if not match:
        return None
    try:
        value = float(match.group(1).replace(",", "."))
    except ValueError:
        return None
    return value if value > 0 else None


def _chunks(text: str, size: int = 4000) -> list[str]:
    return [text[index : index + size] for index in range(0, len(text), size)] or [text]


async def _run_and_reply(message: Message, bot: Bot, session: ChatSession) -> None:
    logger.info("telegram: starting analysis for chat %s", message.chat.id)
    await bot.send_chat_action(message.chat.id, "typing")
    try:
        state = await run_analysis(
            interface="telegram",
            images=list(session.images),
            image_mime_types=list(session.mime_types),
            mpg=float(session.mpg or 0),
            current_location=session.location or LocationInput(),
        )
    except Exception as exc:  # provider or graph failure
        logger.exception("Telegram analysis failed for chat %s", message.chat.id)
        await message.answer(f"Fallo el análisis: {exc}")
        return
    finally:
        session.images.clear()
        session.mime_types.clear()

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
        "telegram: chat=%s session: images=%d mpg=%s location=%s",
        message.chat.id,
        len(session.images),
        session.mpg,
        session.location,
    )
    if not session.images:
        await message.answer("Primero enviá una captura de pantalla de la oferta de carga.")
        return
    if session.mpg is None:
        await message.answer("¿Cuál es el MPG de tu camión? Enviá /mpg 6.5")
        return
    if session.location is None:
        await message.answer(
            "Compartí tu ubicación actual con el botón de adjunto o enviá /location Ciudad, ST."
        )
        return
    await _run_and_reply(message, bot, session)


@router.message(Command("start", "help"))
async def cmd_start(message: Message) -> None:
    await message.answer(HELP)


@router.message(Command("reset"))
async def cmd_reset(message: Message) -> None:
    SESSIONS.pop(message.chat.id, None)
    await message.answer("Sesión limpiada.")


@router.message(Command("mpg"))
async def cmd_mpg(message: Message, command: CommandObject, bot: Bot) -> None:
    value = _parse_mpg(command.args)
    if value is None:
        await message.answer("Uso: /mpg 6.5")
        return
    session = _session(message)
    session.mpg = value
    await message.answer(f"MPG establecido en {value:g}.")
    await _maybe_run(message, bot, session)


@router.message(Command("location"))
async def cmd_location(message: Message, command: CommandObject, bot: Bot) -> None:
    text = (command.args or "").strip()
    if not text:
        await message.answer("Uso: /location Dallas, TX")
        return
    session = _session(message)
    session.location = LocationInput(text=text)
    await message.answer(f"Ubicación establecida en {text}.")
    await _maybe_run(message, bot, session)


@router.message(F.location)
async def on_location(message: Message, bot: Bot) -> None:
    location = message.location
    if location is None:
        return
    session = _session(message)
    session.location = LocationInput(lat=location.latitude, lon=location.longitude)
    await message.answer("Ubicación recibida.")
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

    mpg = _parse_mpg(message.caption)
    if mpg is not None:
        session.mpg = mpg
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

    mpg = _parse_mpg(message.caption)
    if mpg is not None:
        session.mpg = mpg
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
    mpg = _parse_mpg(text) if text.replace(".", "", 1).replace(",", "", 1).isdigit() else None
    if mpg is not None and session.mpg is None:
        session.mpg = mpg
        await message.answer(f"MPG establecido en {mpg:g}.")
    elif session.location is None:
        session.location = LocationInput(text=text)
        await message.answer(f"Ubicación establecida en {text}.")
    else:
        await message.answer("Enviá una captura de la oferta de carga para comenzar el análisis.")
        return
    await _maybe_run(message, bot, session)


async def _poll() -> None:
    settings = get_settings()
    if not settings.telegram_bot_token:
        raise SystemExit("TELEGRAM_BOT_TOKEN no está configurado.")
    bot = Bot(token=settings.telegram_bot_token, default=DefaultBotProperties(parse_mode=None))
    dispatcher = Dispatcher()
    dispatcher.include_router(router)
    await bot.set_my_commands(
        [
            BotCommand(command="mpg", description="Establecer el MPG del camión"),
            BotCommand(command="location", description="Establecer la ubicación actual"),
            BotCommand(command="reset", description="Limpiar la sesión actual"),
            BotCommand(command="help", description="Mostrar cómo usar el bot"),
        ]
    )
    await dispatcher.start_polling(bot)


def run() -> None:
    asyncio.run(_poll())
