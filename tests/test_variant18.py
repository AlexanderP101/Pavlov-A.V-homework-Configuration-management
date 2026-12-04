"""Проверки грамматики, вычислений, формата TOML и запуска CLI."""

import os
import subprocess
import sys
import tomllib
import unittest
from decimal import Decimal
from pathlib import Path

from variant18 import ConfigError, convert

PROJECT = Path(__file__).resolve().parents[1]
SPACED_COMMENT = "  =begin  \r\nanything ] ^{\r\n \t=cut \r\n"
SUCCESS = 0
FAILURE = 1


def decode(source):
    """Проверить синтаксис результата штатным TOML-парсером."""
    return tomllib.loads(convert(source), parse_float=Decimal)


def run_cli(source):
    """Запустить конвертер как модуль Python с указанным stdin."""
    env = {
        **os.environ,
        "PYTHONPATH": str(PROJECT / "src"),
        "PYTHONUTF8": "1",
    }
    return subprocess.run(
        [sys.executable, "-m", "variant18"],
        cwd=PROJECT.parent,
        input=source,
        capture_output=True,
        encoding="utf-8",
        env=env,
        check=False,
    )


class LanguageTests(unittest.TestCase):
    """Проверки опознавания синтаксиса и значения результата."""

    def test_scientific_numbers(self):
        """Обработать знак, точку, прописную E и знаки экспоненты."""
        result = decode("$[a0_: +03.E+2, b: -12.5e-2, c: 0e0, d: ١e١]")
        expected = {"a0_": 300, "b": Decimal("-0.125"), "c": 0, "d": 10}
        self.assertEqual(result, expected)
        self.assertIsInstance(result["a0_"], Decimal)

    def test_comments(self):
        """Пропустить комментарии перед, внутри и после словаря."""
        source = SPACED_COMMENT + "$[\r\n" + SPACED_COMMENT
        source += "x: 1e0,\r\n]\r\n=begin\nlast\n=cut"
        self.assertEqual(decode(source), {"x": 1})

    def test_string_encoding(self):
        """Сохранить Unicode, кавычки, управляющие знаки и переводы строк."""
        content = 'слово "в кавычках" \\ и =begin\n=cut\t\x7f\x00'
        self.assertEqual(
            decode(f"$[text: q({content}), empty: q()]"),
            {"text": content, "empty": ""},
        )

    def test_empty_root_and_nested_dictionaries(self):
        """Разобрать пустые словари и несколько уровней вложенности."""
        self.assertEqual(decode("$[]"), {})
        result = decode("$[outer: $[empty: $[], lab: $[name: q(Мир),],],]")
        self.assertEqual(
            result, {"outer": {"empty": {}, "lab": {"name": "Мир"}}}
        )

    def test_constants_of_all_types(self):
        """Подставить число, строку и словарь под разными ключами."""
        result = decode("""
            (define a 1e1)
            (define title q(Тест))
            (define block $[score: ^{a 1 +}, label: ^{title}])
            $[block: ^{block}, score: ^{a}, direct: ^{q(Строка)}]
        """)
        self.assertEqual(
            result,
            {
                "block": {"score": 11, "label": "Тест"},
                "score": 10,
                "direct": "Строка",
            },
        )

    def test_dictionary_expression_as_root(self):
        """Принять вычисленное выражение, если оно даёт словарь."""
        self.assertEqual(decode("^{ $[x: 7e0] }"), {"x": 7})

    def test_arithmetic(self):
        """Вычислить все операции с правильным порядком операндов."""
        cases = {
            "5 -2 +": 3,
            "1 +2 +": 3,
            "5 2 -": 3,
            "5 2 *": 10,
            "5 2 /": Decimal("2.5"),
            "5 2 mod()": 1,
            "-5 2 mod()": -1,
            "1 2 + 3 *": 9,
            "^{2e0 3 +} 2 *": 10,
            "1e-1 2e-1 +": Decimal("0.3"),
        }
        for expression, expected in cases.items():
            with self.subTest(expression=expression):
                source = "$[value: ^{" + expression + "}]"
                self.assertEqual(decode(source), {"value": expected})


class ErrorTests(unittest.TestCase):
    """Проверки синтаксических и вычислительных ошибок."""

    def test_syntax_errors(self):
        """Отклонить вход, который нарушает грамматику."""
        sources = (
            "",
            "$[key: 1]",
            "$[key: .1e0]",
            "$[key: 1e]",
            "$[Key: 1e0]",
            "$[1key: 1e0]",
            "$[key: 1e0 key2: 2e0]",
            "$[key: 1e0",
            "$[key: q(текст]",
            "$[key: ^{1 2 %}]",
            "$[key: ^{1 2 +]",
            "(define val) $[]",
            "=begin\n$[]",
            "$[] $[]",
        )
        for source in sources:
            with (
                self.subTest(source=source),
                self.assertRaisesRegex(ConfigError, "синтаксическая"),
            ):
                convert(source)

    def test_evaluation_errors(self):
        """Отклонить неверные выражения, ключи и объявления."""
        cases = {
            "$[x: ^{missing}]": "неизвестная константа",
            "(define a ^{a}) $[]": "неизвестная константа",
            "(define a 1e0)(define a 2e0)$[]": "повторное объявление",
            "$[x: $[k: 1e0, k: 2e0]]": "повторный ключ",
            "$[x: ^{}]": "одно значение",
            "$[x: ^{1 2}]": "одно значение",
            "$[x: ^{1 +}]": "два операнда",
            "$[x: ^{q(текст) 2 +}]": "нужны числа",
            "$[x: ^{1 0 /}]": "нулевой делитель",
            "$[x: ^{1 0 mod()}]": "нулевой делитель",
            "q(слово)": "итоговый словарь",
        }
        for source, message in cases.items():
            with (
                self.subTest(source=source),
                self.assertRaisesRegex(ConfigError, message),
            ):
                convert(source)

    def test_error_position(self):
        """Указать строку и столбец проблемного фрагмента."""
        with self.assertRaisesRegex(ConfigError, "Строка 2, столбец 10"):
            convert("$[\n  key: ^{missing}\n]")


class CliTests(unittest.TestCase):
    """Проверки потоков, кодов завершения и конфигураций из README."""

    def test_success_and_failure(self):
        """Направить результат в stdout, а сообщение об ошибке в stderr."""
        success = run_cli("$[port: 8.08e3]")
        self.assertEqual(success.returncode, SUCCESS)
        self.assertEqual(tomllib.loads(success.stdout), {"port": 8080.0})
        self.assertEqual(success.stderr, "")

        failure = run_cli("$[port: 8080]")
        self.assertEqual(failure.returncode, FAILURE)
        self.assertEqual(failure.stdout, "")
        self.assertIn("синтаксическая ошибка", failure.stderr)

    def test_examples(self):
        """Проверить запуск и значения трёх предметных конфигураций."""
        cases = (
            ("web-server", "limits", "request_timeout", 45),
            ("greenhouse", "watering", "liters_per_cycle", 40),
            ("warehouse", "packing", "full_boxes", 4),
        )
        for filename, table, key, expected in cases:
            with self.subTest(example=filename):
                path = PROJECT / "examples" / f"{filename}.conf"
                result = run_cli(path.read_text(encoding="utf-8"))
                self.assertEqual(result.returncode, SUCCESS, result.stderr)
                self.assertEqual(
                    tomllib.loads(result.stdout)[table][key], expected
                )
