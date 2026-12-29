"""The company table loader: the example loads; bad tables are refused with a reason."""

import unittest

from harness.company.table import CompanyError, load
from tests.support import EXAMPLE, copy_example


class TestCompanyTable(unittest.TestCase):
    def setUp(self):
        self.company = copy_example()
        self.toml = self.company / "company.toml"

    def edit(self, old, new):
        text = self.toml.read_text()
        self.assertIn(old, text)
        self.toml.write_text(text.replace(old, new, 1))

    def test_example_loads(self):
        company = load(EXAMPLE)
        self.assertEqual(len(company.agents), 7)
        self.assertEqual(company.agents["checker"].lead, "owner-session")

    def test_agent_name_that_leaves_the_folder_is_refused(self):
        self.edit('name = "ops"', 'name = "../../ops"')
        with self.assertRaises(CompanyError):
            load(self.company)

    def test_kind_without_publishes_is_refused(self):
        self.edit('{ name = "report", publishes = false }', '{ name = "report" }')
        with self.assertRaises(CompanyError):
            load(self.company)

    def test_unknown_placeholder_in_agent_command_is_refused(self):
        self.edit('"{agent}", "--mcp-config"', '"{agnet}", "--mcp-config"')
        with self.assertRaises(CompanyError):
            load(self.company)

    def test_true_is_not_a_number(self):
        self.edit("stuck_after_hours = 6", "stuck_after_hours = true")
        with self.assertRaises(CompanyError):
            load(self.company)

    def test_owner_that_is_not_a_table_is_refused(self):
        self.edit('{ name = "tom", chat_users = ["tom"] },', '"tom",')
        with self.assertRaises(CompanyError):
            load(self.company)


if __name__ == "__main__":
    unittest.main()
