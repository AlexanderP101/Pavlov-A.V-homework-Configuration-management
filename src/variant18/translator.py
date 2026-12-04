"""Синтаксический разбор Lark и вычисление конфигурации."""

import json
import operator
from decimal import Context, Decimal, DecimalException, localcontext
from pathlib import Path

from lark import Lark, Token
from lark.exceptions import UnexpectedInput, VisitError
from lark.visitors import Transformer_NonRecursive, v_args

GRAMMAR = Path(__file__).with_name("grammar.lark")
PARSER = Lark.open(
    GRAMMAR, parser="lalr", propagate_positions=True, maybe_placeholders=False
)
OPERATORS = {
    "+": operator.add,
    "-": operator.sub,
    "*": operator.mul,
    "/": operator.truediv,
    "mod()": operator.mod,
}
BINARY_ARITY = 2
RESULT_COUNT = 1
ARITHMETIC_CONTEXT = Context(prec=28)
STRING_PREFIX_LENGTH = len("q(")


class ConfigError(ValueError):
    """Ошибка конфигурации с позицией во входном тексте."""

    def __init__(self, message, position):
        """Добавить координаты к сообщению об ошибке."""
        super().__init__(
            f"Строка {position.line}, столбец {position.column}: {message}"
        )


def apply_operator(stack, token):
    """Снять два операнда со стека и вернуть на стек результат."""
    if len(stack) < BINARY_ARITY:
        raise ConfigError(f"для {token} нужны два операнда", token)

    right = stack.pop()
    left = stack.pop()
    if not isinstance(left, Decimal) or not isinstance(right, Decimal):
        raise ConfigError(f"для {token} нужны числа", token)

    if token in {"/", "mod()"} and right.is_zero():
        raise ConfigError(f"нулевой делитель для {token}", token)

    try:
        stack.append(OPERATORS[token](left, right))
    except DecimalException as error:
        raise ConfigError(f"ошибка вычисления {token}", token) from error


@v_args(inline=True)
class Evaluator(Transformer_NonRecursive):
    """Вычислить значения дерева разбора в порядке объявления констант."""

    def __init__(self):
        """Создать таблицу констант для одного документа."""
        super().__init__()
        self.constants = {}

    def start(self, *children):
        """Вернуть итоговый словарь конфигурации."""
        return children[-1]

    def definition(self, name, value):
        """Сохранить вычисленное значение константы."""
        if name in self.constants:
            raise ConfigError(f"повторное объявление константы {name}", name)
        self.constants[name] = value

    def reference(self, name):
        """Получить значение ранее объявленной константы."""
        try:
            return self.constants[name]
        except KeyError as error:
            raise ConfigError(f"неизвестная константа {name}", name) from error

    def number(self, token):
        """Разобрать числовое значение."""
        try:
            return Decimal(token)
        except DecimalException as error:
            raise ConfigError(
                "число вне допустимого диапазона", token
            ) from error

    def string(self, token):
        """Извлечь буквальное содержимое строки q(...)."""
        return token[STRING_PREFIX_LENGTH:-1]

    def entry(self, name, value):
        """Сохранить ключ с его позицией для диагностики дубликатов."""
        return name, value

    def dictionary(self, *entries):
        """Собрать словарь с уникальными ключами."""
        result = {}
        for name, value in entries:
            if name in result:
                raise ConfigError(f"повторный ключ {name}", name)
            result[str(name)] = value
        return result

    @v_args(meta=True, inline=True)
    def expression(self, position, *items):
        """Вычислить постфиксное выражение."""
        stack = []
        for item in items:
            if isinstance(item, Token):
                apply_operator(stack, item)
            else:
                stack.append(item)

        if len(stack) != RESULT_COUNT:
            raise ConfigError("выражение должно дать одно значение", position)
        return stack.pop()


def toml_value(value):
    """Записать значение как число, строку или встроенную таблицу TOML."""
    if isinstance(value, dict):
        entries = (
            f"{name} = {toml_value(item)}" for name, item in value.items()
        )
        return "{ " + ", ".join(entries) + " }" if value else "{}"

    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False).replace("\x7f", r"\u007F")

    number = str(value).lower()
    return number if "." in number or "e" in number else number + ".0"


def convert(source):
    """Преобразовать исходный текст в TOML или выбросить ConfigError."""
    try:
        tree = PARSER.parse(source)
    except UnexpectedInput as error:
        context = error.get_context(source).rstrip()
        message = f"синтаксическая ошибка\n{context}"
        raise ConfigError(message, error) from error

    try:
        with localcontext(ARITHMETIC_CONTEXT):
            config = Evaluator().transform(tree)
    except VisitError as error:
        if isinstance(error.orig_exc, ConfigError):
            raise error.orig_exc from error
        raise

    if not isinstance(config, dict):
        position = tree.children[-1].meta
        raise ConfigError("требуется итоговый словарь", position)

    return "".join(
        f"{key} = {toml_value(value)}\n" for key, value in config.items()
    )
