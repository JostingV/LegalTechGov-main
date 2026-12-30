"""Regresión para fechas documentales disponibles solo hasta el minuto."""
import os
import unittest
from unittest.mock import patch


class CaseDatePrecisionTests(unittest.TestCase):
    def test_parser_accepts_minutes_without_inventing_seconds(self):
        defaults = {"DATABASE_URL": "sqlite://", "OIDC_ISSUER": "http://test/realm",
                    "OIDC_INTERNAL_BASE": "http://test/realm", "OIDC_CLIENT_SECRET": "test" * 10,
                    "CASE_PSEUDONYM_KEY": "test" * 10}
        with patch.dict(os.environ, {k: v for k, v in defaults.items() if k not in os.environ}):
            from legaltechgov.modulos.cogep.aplicacion.calendario import parse_dt_str
            value = parse_dt_str("2022-01-24 10:30")
        self.assertIsNotNone(value)
        self.assertEqual((value.year, value.month, value.day, value.hour, value.minute), (2022, 1, 24, 10, 30))


if __name__ == "__main__":
    unittest.main()
