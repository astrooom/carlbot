"""A web app with scripted models, for tests and for trying the pages without an API key."""

from carlbot.brief import CallBrief, PriceLimits
from carlbot.config import Settings
from carlbot.planner import Summary, make_report
from carlbot.web import create_app

from .helpers import SECRET, Script

PASSWORD = "correct horse battery"


class FakePlanner:
    async def make_brief(self, task, name, kind, language, answers=""):
        return CallBrief(contact_name=name, contact_type=kind, language=language,
                         goal="Fråga om bilen och försök få ner priset.",
                         shareable_facts=["Kim kan hämta bilen i januari."], limits=["Lova ingenting."],
                         price=PriceLimits(target=210_000), done_when="Handlaren har gett sitt bästa pris.",
                         open_questions=[] if answers else ["Vad är det högsta du kan betala?"])

    async def summarise(self, talk, task):
        return make_report(talk, Summary(outcome="Handlaren gav ett pris.", promises=["Bilen hålls till fredag."],
                                         open_questions=[], next_step="Ta ställning till erbjudandet."))


def make_app(tmp_path, *turns, **settings):
    script = Script(*turns)
    app = create_app(Settings(approval_secret=SECRET.decode(), app_password=PASSWORD, data_dir=tmp_path, **settings),
                     lambda spend: FakePlanner(), lambda spend: script, lambda spend: None)
    app.state.script = script
    return app
