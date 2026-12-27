"""Fixed lines that code speaks itself, so their meaning never depends on a model."""

from __future__ import annotations

from .offers import Terms

LINES = {
    "sv": {
        "opening": "Hej, jag ringer för {owner}s räkning.",
        "opening_ai": "Hej, jag är en AI-assistent som ringer för {owner}s räkning.",
        "is_ai": "Jag är en AI-assistent som ringer för {owner}s räkning.",
        "defer": "Det måste {owner} godkänna först, så jag kan inte säga ja till något själv.",
        "moment": "Ett ögonblick bara.",
        "unknown": "Det får jag kolla upp och återkomma om.",
        "not_owner": "Nej, jag är en AI-assistent som ringer för {owner}s räkning.",
        "readback": "Innan jag bekräftar vill jag stämma av att vi menar exakt samma sak: {terms}. Stämmer det?",
        "accept": "Då kan jag bekräfta att {owner} har godkänt och accepterar: {terms}.",
        "changed": "Då är villkoren inte desamma som {owner} har godkänt, så jag kan inte bekräfta det nu.",
        "voicemail": "Hej, jag ringer för {owner}s räkning. Vi hör av oss igen. Hej då.",
        "wrong_number": "Oj, då har det blivit fel. Ursäkta att jag störde. Hej då.",
        "still_there": "Hallå, är du kvar?",
        "goodbye": "Tack för pratstunden. {owner} hör av sig. Hej då.",
        "trouble": "Ursäkta, det strular lite här. {owner} får höra av sig igen. Hej då.",
        "conditions": "med villkoren",
    },
    "en": {
        "opening": "Hi, I'm calling on behalf of {owner}.",
        "opening_ai": "Hi, I'm an AI assistant calling on behalf of {owner}.",
        "is_ai": "I'm an AI assistant calling on behalf of {owner}.",
        "defer": "{owner} has to approve that first, so I can't say yes to anything myself.",
        "moment": "Just a moment.",
        "unknown": "I'll have to check that and get back to you.",
        "not_owner": "No, I'm an AI assistant calling on behalf of {owner}.",
        "readback": "Before I confirm, let me check we mean exactly the same thing: {terms}. Is that right?",
        "accept": "Then I can confirm that {owner} has approved and accepts: {terms}.",
        "changed": "Then the terms aren't the ones {owner} approved, so I can't confirm that now.",
        "voicemail": "Hi, I'm calling on behalf of {owner}. We'll try again later. Goodbye.",
        "wrong_number": "Oh, I must have the wrong number. Sorry to bother you. Goodbye.",
        "still_there": "Hello, are you still there?",
        "goodbye": "Thanks for your time. {owner} will be in touch. Goodbye.",
        "trouble": "Sorry, I'm having some trouble here. {owner} will get back to you. Goodbye.",
        "conditions": "on these terms",
    },
}


def line(key: str, lang: str, owner: str, terms: Terms | None = None) -> str:
    text = LINES[lang][key]
    if lang == "sv" and owner[-1:].lower() in "sxz":
        text = text.replace("{owner}s", "{owner}")
    return text.format(owner=owner, terms=describe(terms, lang) if terms else "")


def describe(terms: Terms, lang: str) -> str:
    parts = [terms.what]
    if terms.amount is not None:
        unit = "kr" if terms.currency.upper() == "SEK" else terms.currency.upper()
        parts.append(("för" if lang == "sv" else "for") + f" {terms.amount:,}".replace(",", " ") + f" {unit}")
    text = " ".join(parts)
    if terms.conditions:
        text += f", {LINES[lang]['conditions']}: " + ", ".join(terms.conditions)
    return text
