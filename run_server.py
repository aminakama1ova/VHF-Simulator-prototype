import argparse
import os
import sys
from pathlib import Path
import uvicorn


def resolve_app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def main() -> None:
    app_dir = resolve_app_dir()
    os.chdir(app_dir)
    if str(app_dir) not in sys.path:
        sys.path.insert(0, str(app_dir))

    parser = argparse.ArgumentParser(description="Запуск сервера MB-VHF-DSC")
    parser.add_argument("--host", default="0.0.0.0", help="Хост (по умолчанию 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8000, help="Порт (по умолчанию 8000)")
    parser.add_argument("--ssl-certfile", default="", help="Путь к TLS-сертификату (cert.pem)")
    parser.add_argument("--ssl-keyfile", default="", help="Путь к приватному ключу (key.pem)")
    args = parser.parse_args()

    uvicorn_kwargs = {
        "app": "main:app",
        "host": args.host,
        "port": args.port,
        "reload": False,
        "log_level": "info",
    }

    if args.ssl_certfile and args.ssl_keyfile:
        cert_path = Path(args.ssl_certfile)
        key_path = Path(args.ssl_keyfile)
        if not cert_path.exists() or not key_path.exists():
            print(f"Ошибка: не найден сертификат или ключ: {cert_path}, {key_path}")
            sys.exit(1)
        uvicorn_kwargs["ssl_certfile"] = str(cert_path)
        uvicorn_kwargs["ssl_keyfile"] = str(key_path)

    uvicorn.run(**uvicorn_kwargs)


if __name__ == "__main__":
    main()