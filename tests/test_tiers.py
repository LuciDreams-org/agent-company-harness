"""Second-table row 9: tier 3 kinds are refused with no bypass; a company may change other tiers."""

import dataclasses
import unittest

from harness.approvals import tiers
from harness.company.table import load
from tests.support import copy_example


class TestTiers(unittest.TestCase):
    def setUp(self):
        self.company = load(copy_example())

    def with_(self, **changes):
        return dataclasses.replace(self.company, **changes)

    def test_default_list(self):
        self.assertEqual(tiers.tier(self.company, "email"), 2)
        self.assertEqual(tiers.tier(self.company, "post"), 2)
        self.assertEqual(tiers.tier(self.company, "guide-edit"), 1)
        self.assertEqual(tiers.tier(self.company, "money-out"), 3)
        self.assertEqual(tiers.tier(self.company, "something-new"), 2)  # not named: a person is asked

    def test_override_moves_a_kind_but_never_out_of_tier_3(self):
        company = self.with_(tier_overrides={"post": 0, "delete-backup": 0, "money-out": 2})
        self.assertEqual(tiers.tier(company, "post"), 0)
        self.assertEqual(tiers.tier(company, "delete-backup"), 3)
        self.assertEqual(tiers.tier(company, "money-out"), 3)

    def test_override_can_block_a_kind(self):
        company = self.with_(tier_overrides={"email": 3})
        self.assertIn("blocked", tiers.why_not_requestable(company, "email"))

    def test_requestable_needs_enabled_tier_2_and_a_program(self):
        self.assertEqual(tiers.why_not_requestable(self.company, "email"), "")
        self.assertIn("not on the enabled list", tiers.why_not_requestable(self.company, "invoice"))
        free = self.with_(tier_overrides={"post": 0})
        self.assertIn("needs no person", tiers.why_not_requestable(free, "post"))
        no_program = self.with_(adapters={k: v for k, v in self.company.adapters.items() if k != "email"})
        self.assertIn("no program", tiers.why_not_requestable(no_program, "email"))


if __name__ == "__main__":
    unittest.main()
