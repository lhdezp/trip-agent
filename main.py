import os
import sys


def _init_logging() -> None:
    from app.logging_setup import setup_logging

    setup_logging()


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    _init_logging()

    if command == "api":
        import uvicorn

        uvicorn.run(
            "app.api:app",
            host=os.getenv("HOST", "0.0.0.0"),
            port=int(os.getenv("PORT", "8000")),
            log_level=os.getenv("LOG_LEVEL", "info"),
        )
    elif command == "telegram":
        from app.telegram_bot import run

        run()
    else:
        print("Usage: python main.py api | telegram")


if __name__ == "__main__":
    main()
