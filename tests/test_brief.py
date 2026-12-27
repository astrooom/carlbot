from carlbot.brief import CallBrief, PriceLimits
from carlbot.planner import Summary, check_prices, make_report
from carlbot.prompts import conversation_prompt

from .helpers import Call, car_brief, offer


def test_secret_prices_never_reach_the_phone_model():
    prompt = conversation_prompt(car_brief(), "Kim")
    for secret in ("210", "218", "bonus"):
        assert secret not in prompt


def test_a_brief_that_leaks_a_secret_cannot_be_used():
    assert car_brief(goal="Få ner priset till 210 000 kr.").problems()
    assert car_brief(limits=["Gå inte över tvåhundraarton tusen."]).problems()
    assert car_brief(shareable_facts=["Kim just got a bonus."]).problems()
    assert not car_brief().problems()


def test_prices_the_owner_never_wrote_are_dropped():
    brief = CallBrief(goal="Köp bil", price=PriceLimits(target=210_000, limit=230_000, may_say=[199_000]))
    check_prices(brief, "My target is 210,000 kr.")
    assert (brief.price.target, brief.price.limit, brief.price.may_say) == (210_000, None, [])
    assert brief.open_questions


async def test_the_report_uses_exact_records_and_flags_strange_numbers():
    call = Call()
    await call.hear("Hej, den kostar 219 000 kr.", [offer(219_000)], ["Kan ni gå ner något?"])
    summary = Summary(outcome="De vill ha 219 000 kr men kan gå ner till 199 000 kr.", promises=[], open_questions=[],
                      next_step="Ring igen.")
    report = make_report(call.talk, summary)
    assert report.offers == ["Skoda Octavia för 219 000 kr [noted]"]
    assert report.accepted is None
    assert len(report.warnings) == 1 and "199000" in report.warnings[0]


async def test_a_price_difference_in_the_summary_is_not_strange():
    call = Call()
    await call.hear("Den kostar 219 000 kr.", [offer(219_000)], ["Kan ni gå ner något?"])
    await call.hear("Okej, 214 000 kr.", [offer(214_000)], ["Tack."])
    summary = Summary(outcome="Priset sjönk med 5 000 kr.", promises=[], open_questions=[], next_step="")
    assert make_report(call.talk, summary).warnings == []
