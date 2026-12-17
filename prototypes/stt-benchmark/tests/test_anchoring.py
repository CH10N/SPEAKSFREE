import unittest

from src.anchoring import StableLine


class StableLineTests(unittest.TestCase):
    def test_words_lock_after_two_reads_agree(self):
        line = StableLine()
        self.assertEqual(line.update("Ik ga morgen"), ("", "Ik ga morgen"))
        self.assertEqual(line.update("Ik ga morgen naar"), ("Ik ga morgen", "naar"))
        self.assertEqual(
            line.update("Ik ga morgen naar de markt"), ("Ik ga morgen naar", "de markt")
        )

    def test_locked_words_never_change(self):
        line = StableLine()
        line.update("Het weer is mooi")
        line.update("Het weer is mooi vandaag")
        # The model now hears the start differently; the locked words stay.
        stable, tail = line.update("Het weer was mooi vandaag hoor")
        self.assertEqual(stable, "Het weer is mooi vandaag")
        self.assertEqual(tail, "hoor")

    def test_punctuation_and_case_do_not_block_locking(self):
        line = StableLine()
        line.update("ja, dat klopt")
        stable, tail = line.update("Ja dat klopt.")
        self.assertEqual(stable, "Ja dat klopt.")
        self.assertEqual(tail, "")

    def test_final_keeps_locked_words(self):
        line = StableLine()
        line.update("Wil je nog wat")
        line.update("Wil je nog wat koffie")
        self.assertEqual(
            line.merge_final("Wil je nog wat koffie of thee?"), "Wil je nog wat koffie of thee?"
        )
        line = StableLine()
        line.update("de meeste moderne telescopen")
        line.update("de meeste moderne telescopen zijn")
        self.assertEqual(
            line.merge_final("De meeste moderne onderzoekstelescopen zijn enorm."),
            "De meeste moderne onderzoekstelescopen zijn enorm.",
        )

    def test_final_uses_anchor_when_start_differs(self):
        line = StableLine()
        line.update("Opa zegt dat het koud is")
        line.update("Opa zegt dat het koud is buiten")
        merged = line.merge_final("Opa zei dat het koud is buiten vandaag.")
        self.assertEqual(merged, "Opa zegt dat het koud is buiten vandaag.")

    def test_bad_read_keeps_screen_still(self):
        line = StableLine()
        line.update("We gaan zo eten")
        line.update("We gaan zo eten hoor")
        self.assertEqual(line.update("Uh"), ("We gaan zo eten", "hoor"))


if __name__ == "__main__":
    unittest.main()
