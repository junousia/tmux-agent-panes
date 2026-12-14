import unittest

from agent_panes.api.validation import validate
from agent_panes.shared.errors import Failure


class AddressValidationTest(unittest.TestCase):
    def test_accepts_numeric_and_lettered_core_addresses(self):
        for address in ("t7", "t14", "t19", "t1b", "t1a", "t2f0"):
            with self.subTest(address=address):
                validate("get", {"address": address})

    def test_rejects_non_core_addresses(self):
        for address in ("", "t", "T1b", "1b", "t1/b", "t1b ", "machine/t7", "t-1", "t1;rm"):
            with self.subTest(address=address):
                with self.assertRaises(Failure):
                    validate("get", {"address": address})


if __name__ == "__main__":
    unittest.main()
