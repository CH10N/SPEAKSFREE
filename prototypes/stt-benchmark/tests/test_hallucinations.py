import pytest

from src.hallucinations import collapse_loops, remove_hallucinations
from src.live_app import dutch_cleanup


@pytest.mark.parametrize(
    "text",
    [
        "Ondertiteling door de Amara.org gemeenschap",
        "Ondertiteld door: Jan de Vries",
        "Ondertiteling TV Gelderland 2021",
        "Bedankt voor het kijken!",
        "Bedankt voor het kijken naar deze video.",
        "Dank je wel voor het luisteren.",
        "Vergeet niet te abonneren op het kanaal.",
        "Abonneer en like!",
        "Tot de volgende video!",
        "www.tvgelderland.nl",
        "[MUZIEK]",
        "(applaus)",
        "*gelach*",
        "♪ ♪",
        "...",
        "Muziek.",
    ],
)
def test_made_up_lines_are_dropped(text):
    assert remove_hallucinations(text) == ""
    assert dutch_cleanup(text) == ""


@pytest.mark.parametrize(
    "text",
    [
        "Bedankt voor het eten, oma.",
        "Heb je de ondertiteling op de tablet al gezien?",
        "Ik heb gisteren naar TV Gelderland gekeken, best leuk.",
        "Wil je nog wat muziek opzetten?",
        "Ja ja ja, dat weet ik.",
        "Tot de volgende keer dan, oma!",
    ],
)
def test_real_sentences_stay(text):
    assert remove_hallucinations(text) == text


def test_made_up_tail_after_real_sentence_is_cut():
    assert remove_hallucinations("Lekker gegeten. Ondertiteling door de Amara.org gemeenschap") == "Lekker gegeten."


def test_phrase_loop_is_folded():
    assert collapse_loops("en dan en dan en dan en dan gaan we eten.") == "en dan gaan we eten."
    assert collapse_loops("Het is koud. Het is koud. Het is koud. Het is koud.") == "Het is koud."


def test_single_word_loop_keeps_two():
    assert collapse_loops("nee nee nee nee nee nee nee.") == "nee nee."
    assert collapse_loops("nee nee nee, echt niet") == "nee nee nee, echt niet"
