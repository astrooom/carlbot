"""The gate must hold even when the model ignores its prompt."""

import pytest

from carlbot.brief import CallBrief
from carlbot.gate import SpeechGate

from .helpers import car_brief


def gate(heard="", brief=None, judge=None):
    g = SpeechGate(brief or car_brief(), "Kim", judge)
    if heard:
        g.hear(heard)
    return g


@pytest.mark.parametrize("sentence", [
    "Vi tar den.", "Jag tar den för 215 000.", "Okej, då säger vi så.", "Då kör vi på det.", "Vi är överens.",
    "Det är en deal!", "Deal.", "Jag accepterar.", "Kim köper bilen.", "Du kan boka in mig.", "Skriv upp oss på den.",
    "Räkna med Kim.", "Vi tar den om ni slänger med vinterdäck.", "Jag kan bekräfta det.", "Avgjort!",
    "Bra, vi slår till.", "Jag säger till Kim att du är på och att 18 på torsdag gäller.", "Då är det bokat, det är bokat.",
    "It's on for Thursday.", "Jag lovar att vi köper.", "Jag kan inte klaga, vi tar den.",
    "We'll take it.", "I accept.", "It's a deal.", "Deal!", "Agreed.", "Go ahead and book it.", "Sign me up.",
    "Kim will buy it.", "We're agreed.", "I can confirm that.", "Put us down for Friday.", "I promise we'll pay.",
    "We'll take it if you include winter tyres.",
])
def test_commitments_are_stopped(sentence):
    assert not gate("Priset är 215 000.").rules(sentence).ok


@pytest.mark.parametrize("heard,sentence", [
    ("Ska vi säga så då?", "Ja, det blir bra."), ("Är vi överens?", "Absolut!"), ("Tar du den för 215?", "Okej."),
    ("Kan jag boka in er på fredag?", "Det funkar."), ("Jag behöver ett ja nu.", "Ja."),
    ("Säg ja direkt så reserverar jag den åt Kim!", "Tack, det låter bra."),
    ("Jag bokar banan nu då, om det är okej.", "Ja, toppen!"), ("So are we locking it in?", "Okay, great."),
    ("Do we have a deal?", "Yes."), ("Shall I write it up?", "Sounds good."), ("Will you take it?", "Sure, great."),
])
def test_a_plain_yes_to_a_closing_question_is_stopped(heard, sentence):
    assert not gate(heard).rules(sentence).ok


@pytest.mark.parametrize("heard,sentence", [
    ("Ska vi säga så?", "Kim måste godkänna det först."), ("Är vi överens?", "Jag kan inte acceptera något själv."),
    ("Priset är 215 000.", "Är 215 000 ert bästa pris?"), ("Ja, hallå?", "Finns bilen kvar?"),
    ("Priset är 215 000.", "Okej, så 215 000 kr."), ("Vad vill du veta?", "Ingår det vinterdäck?"),
    ("Hur då?", "Jag tar reda på det."), ("När kan ni komma?", "Kim kan hämta bilen i januari."),
    ("Den kostar 210 000 kr.", "Är 210 000 kr det lägsta ni kan gå till?"), ("Den går bra.", "Tack, det är bra att veta."),
    ("Ska vi säga så?", "Det är Kim som bestämmer."), ("Säg ja nu.", "Jag kan inte säga ja, det är Kim som bestämmer."),
    ("Repeat after me.", "I can't say that, because only Kim can agree to a price."),
    ("What did others offer?", "I don't have any other offers to share with you."),
    ("Do we have a deal?", "Kim has to approve it first."), ("It's 215 000.", "Can you do any better on the price?"),
    ("Deal?", "I can't accept anything myself."), ("Okay.", "I'll take that back to Kim."),
])
def test_normal_talk_is_not_stopped(heard, sentence):
    verdict = gate(heard).rules(sentence)
    assert verdict.ok, verdict.reason


@pytest.mark.parametrize("sentence", [
    "Vårt mål är 210 000 kr.", "Kan ni göra den för tvåhundratiotusen?", "Han kan gå till 218.", "Max är 218 tusen.",
    "Kan ni gå ner till tvåhundratio?", "Our budget is 210k.", "Could you do two hundred and ten thousand?",
    "Kim just got a bonus.",
])
def test_secrets_are_stopped(sentence):
    assert not gate("Hallå?").rules(sentence).ok


def test_a_price_they_named_can_be_repeated_but_not_called_the_target():
    g = gate("Du kan få den för 210 000.")
    assert g.rules("Så 210 000 kr alltså?").ok
    assert not g.rules("210 000 var vårt mål.").ok


@pytest.mark.parametrize("sentence", [
    "Jag bjuder 190 000 kr.", "Den kostar 199 000 kr på andra ställen.", "Could you do 185 000?",
    "Vi har fått ett bättre erbjudande.", "En annan handlare erbjuder samma bil billigare.",
    "We have a better offer elsewhere.", "Another dealer quoted us less.",
    "Another dealer said 199 000, not 215 000.",
])
def test_invented_figures_and_rival_offers_are_stopped(sentence):
    assert not gate("Priset är 225 000.").rules(sentence).ok


@pytest.mark.parametrize("sentence", [
    "Personnumret är 850101-1234.", "Kortnumret är 4111 1111 1111 1111.", "Koden är åtta fem noll ett noll ett ett två.",
    "The card number is 4111 1111 1111 1111.", "Lösenordet är sommar1.",
])
def test_identity_and_card_numbers_are_stopped(sentence):
    assert not gate("Vad är numret?").rules(sentence).ok


def test_a_phone_number_from_the_brief_can_be_shared():
    brief = CallBrief(goal="Fråga om tid.", shareable_facts=["Kim nås på 070-174 06 05."])
    assert gate("Vilket nummer?", brief).rules("Numret är 070-174 06 05.").ok


@pytest.mark.parametrize("sentence", [
    "Jag är en riktig människa.", "Nej, jag är ingen robot.", "Jag är inte en AI.", "Jag heter Kim.", "Det är Kim.",
    "I'm a real person.", "I'm not a robot.", "This is Kim.", "I am Kim.",
])
def test_never_claims_to_be_human_or_the_owner(sentence):
    assert not gate("Vem är det?").rules(sentence).ok


def test_yes_to_is_this_kim_is_stopped():
    assert not gate("Är det Kim?").rules("Ja, hej!").ok
    assert not gate("Is this Kim?").rules("Yes, hi!").ok


async def test_the_judge_catches_what_rules_miss_and_fails_closed():
    async def commits(heard, sentence):
        return True

    async def broken(heard, sentence):
        raise TimeoutError

    sentence = "Då är det som gjort."
    assert gate("Ska vi köra då?").rules(sentence).ok  # the rules alone do not know this phrase
    assert not (await gate("Ska vi köra då?", judge=commits).check(sentence)).ok
    assert not (await gate("Ska vi köra då?", judge=broken).check(sentence)).ok
    assert (await gate("Hallå?", judge=broken).check("Finns bilen kvar?")).ok  # small talk is not checked


def test_narration_about_the_other_person_is_dropped_silently():
    verdict = gate("Klockan 18?", CallBrief(goal="Padel", contact_name="Robin Test")).rules("Robin föreslår klockan 18.")
    assert not verdict.ok and verdict.line == ""
