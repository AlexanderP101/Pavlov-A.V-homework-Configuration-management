"""Преобразование учебного конфигурационного языка в TOML."""

from .translator import ConfigError, convert

__all__ = ["ConfigError", "convert"]
