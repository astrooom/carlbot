import pytest

from carlbot.numbers import amounts, find_numbers, long_digit_strings, to_speech


@pytest.mark.parametrize("text", [
    "210 000 kr", "210.000 kr", "210,000 kr", "210k", "210 tusen", "tvåhundratiotusen kronor", "två hundra tio tusen",
    "two hundred and ten thousand", "two hundred ten thousand kronor",
])
def test_the_same_price_in_every_form(text):
    assert amounts(text) == {210_000}


@pytest.mark.parametrize("text,values", [
    ("tjugoen tusen fem hundra", {21_500}), ("ettusen femhundra", {1500}), ("en miljon tvåhundratusen", {1_200_000}),
    ("fem sex sju", {5, 6, 7}), ("entusiastisk sextant", set()), ("one million two hundred thousand", {1_200_000}),
])
def test_number_words(text, values):
    assert amounts(text) == values


def test_money_is_marked():
    assert [f.money for f in find_numbers("2 år och 500 kr")] == [False, True]


@pytest.mark.parametrize("lang,text,spoken", [
    ("sv", "Priset är 210 000 kr.", "Priset är tvåhundratio tusen kronor."),
    ("sv", "21 500 kr", "tjugoen tusen femhundra kronor"),
    ("sv", "Vi ses 2027-01-14 kl. 14:30.", "Vi ses den fjortonde januari fjorton och trettio."),
    ("sv", "070-174 06 05", "noll sju noll, ett sju fyra, noll sex, noll fem"),
    ("sv", "ABC123", "A B C, ett två tre"),
    ("en", "It is 210 000 kr.", "It is two hundred and ten thousand kronor."),
    ("en", "See you 2027-01-14 14:30", "See you the fourteenth of January two thirty p.m."),
    ("en", "+46 70 174 06 05", "zero seven zero, one seven four, zero six, zero five"),
])
def test_spoken_forms(lang, text, spoken):
    assert to_speech(text, lang) == spoken


def test_long_numbers_are_found_when_spoken():
    assert long_digit_strings("noll sju noll ett sju fyra noll sex noll fem") == {"0701740605"}
