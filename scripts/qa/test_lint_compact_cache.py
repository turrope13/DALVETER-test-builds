#!/usr/bin/env python3
"""Read-only format fixtures for Gradle 8.9's compact files-2.1 key."""
import hashlib
import io
from pathlib import Path
import runpy
import unittest

# Observed in the verified store for com.android.tools.external.org-jetbrains:uast:31.7.3.
# The artifact itself is not a test input or a repository addition.
UAST_SHA1 = "08ce7f3aca281a6e943fbb13d20e753680a72cd3"
UAST_COMPACT_KEY = "8ce7f3aca281a6e943fbb13d20e753680a72cd3"
UAST_SHA256 = "46828281e96a3c52c14db267873b47121ad97758e654013cdb85e7bb6add92cf"


class CompactGradleCacheKeyTests(unittest.TestCase):
    def test_exact_leading_zero_spellings(self):
        self.assertEqual(len(UAST_COMPACT_KEY), 39)
        self.assertTrue(helper["matches_store_key"](UAST_COMPACT_KEY, UAST_SHA1))
        self.assertFalse(helper["matches_store_key"](UAST_SHA1, UAST_SHA1))
        self.assertFalse(helper["matches_store_key"]("00" + UAST_COMPACT_KEY, UAST_SHA1))
        self.assertFalse(helper["matches_store_key"](UAST_COMPACT_KEY, "0" * 40))

    def test_malformed_or_wrong_addresses(self):
        for wrong in ("", "0", "a" * 41, UAST_COMPACT_KEY.upper(), "g" + UAST_COMPACT_KEY[1:],
                      "../" + UAST_COMPACT_KEY, UAST_COMPACT_KEY + "\n", UAST_COMPACT_KEY[1:],
                      "1" + UAST_COMPACT_KEY[1:]):
            with self.subTest(wrong=wrong):
                self.assertFalse(helper["matches_store_key"](wrong, UAST_SHA1))

    def test_payload_is_recomputed_and_sha256_retained(self):
        original = b"synthetic DALVETER cache receipt fixture\n"
        key = hashlib.sha1(original, usedforsecurity=False).hexdigest().lstrip("0")
        expected = hashlib.sha256(original).hexdigest()
        self.assertEqual(helper["cache_content"](io.BytesIO(original), len(original), key), expected)
        for payload, size, address in (
            (b"A" + original[1:], len(original), key),
            (original + b"x", len(original), key),
            (original[:-1], len(original), key),
            (original, len(original), "0" + key),
            (original, len(original), ("2" if key[0] == "1" else "1") + key[1:]),
        ):
            with self.assertRaises(ValueError):
                helper["cache_content"](io.BytesIO(payload), size, address)


if __name__ == "__main__":
    helper = runpy.run_path(str(Path(__file__).with_name("lint_pair_receipt.py")))
    unittest.main()
