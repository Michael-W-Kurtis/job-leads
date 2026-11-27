"""Unit tests for salary parsing and unpaid / equity-only detection."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fetch_jobs as fj


class ParsePay(unittest.TestCase):
    def test_existing_range_formats(self):
        self.assertEqual(fj.parse_pay("$150,000–$180,000"), (150000, 180000))
        self.assertEqual(fj.parse_pay("$90,000–$120,000"), (90000, 120000))
        self.assertEqual(fj.parse_pay("$140K–$160K"), (140000, 160000))
        self.assertEqual(fj.parse_pay("$90K to $120K"), (90000, 120000))

    def test_no_commas_cents_and_single_figures(self):
        lo, hi = fj.parse_pay("The salary range for the role is $66482.07 - $75000 Annually.")
        self.assertAlmostEqual(lo, 66482.07)
        self.assertEqual(hi, 75000)
        lo, hi = fj.parse_pay("The salary range for the role is $66,482.07 - $75,000 Annually.")
        self.assertAlmostEqual(lo, 66482.07)
        self.assertEqual(hi, 75000)
        self.assertEqual(fj.parse_pay("$140000 - $150000"), (140000, 150000))
        self.assertEqual(fj.parse_pay("Base salary is $151,000."), (151000, 151000))
        self.assertEqual(fj.parse_pay("Pay: $155K per year."), (155000, 155000))

    def test_estimated_and_predicted_are_ignored(self):
        self.assertEqual(
            fj.parse_pay("$155,319\nper year - estimated\nPart time"),
            (None, None),
        )
        self.assertEqual(
            fj.parse_pay("Estimated pay $155,319 per year"),
            (None, None),
        )
        # A real posted range later in the text still counts.
        lo, hi = fj.parse_pay(
            "$155,319\nper year - estimated\n"
            "The salary range for the role is $66,482.00 - $75,000 Annually."
        )
        self.assertEqual((lo, hi), (66482.00, 75000))

    def test_hourly_task_and_stipends_are_not_annual(self):
        self.assertEqual(fj.parse_pay("Compensation: $80–$150 per task"), (None, None))
        self.assertEqual(fj.parse_pay("Wellbeing fund - $150 quarterly"), (None, None))
        self.assertEqual(fj.parse_pay("$25 per hour"), (None, None))

    def test_empty(self):
        self.assertEqual(fj.parse_pay(""), (None, None))
        self.assertEqual(fj.parse_pay(None), (None, None))


class EquityAndGigs(unittest.TestCase):
    def test_equity_only_language(self):
        self.assertTrue(fj.equity_only(
            "THIS IS AN EQUITY (COMPANY SHARES) ROLE ONLY. THERE IS NO BASE SALARY."
        ))
        self.assertTrue(fj.equity_only(
            "We currently offer ONLY an equity-based compensation model."
        ))
        self.assertFalse(fj.equity_only("This is an unpaid role."))
        self.assertFalse(fj.equity_only(
            "Competitive base salary plus equity."
        ))
        self.assertFalse(fj.equity_only("DevOps Engineer on a salaried team."))

    def test_unpaid_language(self):
        self.assertTrue(fj.unpaid("This is an unpaid role."))
        self.assertFalse(fj.unpaid(
            "THIS IS AN EQUITY (COMPANY SHARES) ROLE ONLY. THERE IS NO BASE SALARY."
        ))
        self.assertFalse(fj.unpaid("Competitive base salary plus equity."))

    def test_per_task_and_ai_training(self):
        self.assertTrue(fj.per_task_pay("Compensation: $80–$150 per task"))
        self.assertFalse(fj.per_task_pay("Complete each task in the runbook."))
        self.assertTrue(fj.ai_training_gig(
            "contribute to AI training projects focused on hardware"
        ))
        self.assertFalse(fj.ai_training_gig("AI Platform Engineer for production inference."))


if __name__ == "__main__":
    unittest.main()
