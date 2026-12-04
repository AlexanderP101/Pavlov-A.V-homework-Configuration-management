"""Интерфейс командной строки для конвертера."""

import argparse
import sys

from .translator import ConfigError, convert

EXIT_FAILURE = 1


def main():
    """Прочитать stdin, вывести TOML в stdout и вернуть код завершения."""
    parser = argparse.ArgumentParser(
        description="Преобразовать конфигурацию варианта 18 из stdin в TOML."
    )
    parser.parse_args()

    try:
        result = convert(sys.stdin.buffer.read().decode("utf-8"))
        sys.stdout.write(result)
    except (ConfigError, OSError, UnicodeError) as error:
        print(f"Ошибка: {error}", file=sys.stderr)
        return EXIT_FAILURE
    except RecursionError:
        print("Ошибка: слишком глубокая вложенность словарей", file=sys.stderr)
        return EXIT_FAILURE
    return 0


if __name__ == "__main__":
    sys.exit(main())
