import unittest

from src.summary import shorten, shorten_live


class SummaryTests(unittest.TestCase):
    def test_fillers_and_lead_ins_go(self):
        self.assertEqual(
            shorten("Ja, nou, ik ik ik vind dat eigenlijk gewoon een goed idee, weet je."),
            "Ik vind dat een goed idee.",
        )
        self.assertEqual(shorten("Eh, ik ga morgen zeg maar naar de markt."), "Ik ga morgen naar de markt.")

    def test_nods_disappear(self):
        for nod in ("Ja.", "- Ja.", "Oké.", "Haha, ja precies.", "Hm hm."):
            self.assertEqual(shorten(nod), "", nod)
        self.assertEqual(shorten("Oké. Maar waarom?"), "Maar waarom?")

    def test_meaning_stays(self):
        self.assertEqual(shorten("Nee."), "Nee.")
        self.assertEqual(shorten("Ik kom niet."), "Ik kom niet.")
        self.assertEqual(shorten("Het is een gewoon huis."), "Het is een gewoon huis.")
        self.assertEqual(shorten("Nee ja, dat weet ik niet."), "Dat weet ik niet.")

    def test_repeats_collapse(self):
        self.assertEqual(shorten("Dat is dat is mooi."), "Dat is mooi.")

    def test_live_words(self):
        self.assertEqual(shorten_live("Ja, nou ik ga", "eh naar de"), ("Ik ga", "naar de"))
        self.assertEqual(shorten_live("", ""), ("", ""))


if __name__ == "__main__":
    unittest.main()
