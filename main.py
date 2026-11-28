import os
import sys


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else ""

    if command == "api":
        import uvicorn

        uvicorn.run(
            "app.api:app",
            host=os.getenv("HOST", "0.0.0.0"),
            port=int(os.getenv("PORT", "8000")),
        )
    elif command == "telegram":
        from app.telegram_bot import run

        run()
    else:
        print("Usage: python main.py api | telegram")


if __name__ == "__main__":
    main()
