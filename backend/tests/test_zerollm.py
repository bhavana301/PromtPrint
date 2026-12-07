import unittest

from zerollm import solve


class NumericPrecisionTests(unittest.TestCase):
    def test_small_nonzero_results_keep_their_sign_and_magnitude(self):
        for prompt, expected in (
            ("1 / 1000000000", "1e-9"),
            ("1 / -1000000000", "-1e-9"),
            ("0.001% of 0.001", "1e-8"),
            ("sqrt(0.00000000000001)", "1e-7"),
            ("convert 0.000001 in to cm", "0.00000254 cm"),
        ):
            with self.subTest(prompt=prompt):
                result = solve(prompt)
                self.assertEqual(result["answer"], expected)
                self.assertTrue(result["check"].endswith(expected))

    def test_decimal_calculation_avoids_binary_float_error(self):
        self.assertEqual(solve("0.1 + 0.2")["answer"], "0.3")
        self.assertEqual(solve("9007199254740992.1 - 9007199254740992")["answer"], "0.1")
        self.assertEqual(solve("9,007,199,254,740,992 + 0.1")["answer"], "9,007,199,254,740,992.1")

    def test_formatting_preserves_grouping_and_normalizes_true_zero(self):
        self.assertEqual(solve("18% of 2,450")["answer"], "441")
        self.assertEqual(solve("999 + 1")["answer"], "1,000")
        self.assertEqual(solve("-0.001 - -0.001")["answer"], "0")
        self.assertEqual(solve("sort numbers: 2, -0.00000001, 1.5")["answer"], "-1e-8, 1.5, 2")

    def test_conversion_uses_consistent_rounding_in_answer_and_explanation(self):
        for prompt, expected in (
            ("convert 1 mi to km", "1.609344 km"),
            ("convert 0.001 cm to inches", "0.0003937007874015748 in"),
            ("convert -40 c to f", "-40 °F"),
        ):
            with self.subTest(prompt=prompt):
                result = solve(prompt)
                self.assertEqual(result["answer"], expected)
                self.assertTrue(result["check"].endswith(expected))

    def test_floor_and_modulo_keep_python_sign_rules(self):
        for prompt, expected in (("-7 // 3", "-3"), ("-7 % 3", "2"), ("7 % -3", "-2"), ("0 ^ 0", "1")):
            with self.subTest(prompt=prompt):
                self.assertEqual(solve(prompt)["answer"], expected)

    def test_invalid_or_unbounded_calculations_fall_through(self):
        for prompt in ("42", "12,34 + 1", "1 / 0", "((99^99)^99)^99", "sort numbers: 1.2.3"):
            with self.subTest(prompt=prompt):
                self.assertIsNone(solve(prompt))
