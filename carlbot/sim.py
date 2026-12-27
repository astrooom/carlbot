"""Text simulator: you play the person being called, and the owner. No phone, only small model costs.

  python -m carlbot.sim "Call the dealer about the Skoda Octavia. My target is 210,000 kr." --lang sv

Type what the other person says. Commands: /approve ID, /reject ID, /counter ID AMOUNT, /silence, /quit
"""

from __future__ import annotations

import argparse
import asyncio
import os
import secrets
import time

from .config import Settings
from .engine import Conversation, Hangup, Keys, Say
from .llm import Claude, ClaudeJudge, Spend
from .numbers import to_speech
from .offers import ApprovalError, OwnerDesk
from .phrases import describe
from .planner import Planner


async def ask(prompt: str) -> str:
    return (await asyncio.to_thread(input, prompt)).strip()


async def play(actions, started: float) -> None:
    first = True
    async for action in actions:
        delay = f"  ({time.monotonic() - started:.1f}s)" if first else ""
        first = False
        if isinstance(action, Say):
            print(f"  Carlbot [{action.lang}]: {to_speech(action.text, action.lang)}{delay}")
        elif isinstance(action, Keys):
            print(f"  [presses {action.keys}]")
        elif isinstance(action, Hangup):
            print(f"  [hangs up: {action.reason}]")


async def run(args: argparse.Namespace) -> None:
    settings, spend = Settings.from_env(), Spend()
    if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
        raise SystemExit("Add ANTHROPIC_API_KEY to .env first.")
    planner = Planner(settings.planning_model, spend)
    answers = ""
    while True:
        print("Writing the brief...")
        brief = await planner.make_brief(args.task, args.name, args.type, args.lang, answers)
        print(brief.model_dump_json(indent=2, exclude={"id"}))
        for problem in brief.problems():
            print(f"PROBLEM: {problem}")
        reply = await ask("Approve? [y = yes, q = quit, or type answers and changes] ")
        if reply.lower() == "q":
            return
        if reply.lower() in ("y", "yes", "ja") and not brief.problems():
            break
        answers += "\n" + reply

    desk = OwnerDesk(secrets.token_bytes(32))

    async def notify(offer) -> None:
        print(f"  >> To {settings.owner_name}: offer {offer.id}: {describe(offer.terms, args.lang)}")

    call = Conversation(brief, settings.owner_name, Claude(args.model or settings.conversation_model, spend),
                        desk.reader(), ClaudeJudge(settings.judge_model, spend), notify)
    print("\nThe phone is ringing. Answer it.")
    while not call.ended:
        text = await ask("You: ")
        started, words = time.monotonic(), text.split()
        try:
            if text == "/quit":
                await play(call.time_up(), started)
            elif text == "/silence":
                await play(call.silence(), started)
            elif text.startswith(("/approve", "/reject")):
                decision = "approved" if words[0] == "/approve" else "rejected"
                await play(call.owner_decided(desk.decide(words[1], decision)), started)
            elif text.startswith("/counter"):
                await play(call.owner_decided(desk.decide(words[1], "countered"), int(words[2])), started)
            else:
                await play(call.hear(text), started)
        except (ApprovalError, IndexError, ValueError) as error:
            print(f"  ! {error}")
    print("\nWriting the summary...")
    print((await planner.summarise(call, args.task)).model_dump_json(indent=2))
    for sentence, reason in call.notes.blocked:
        print(f"Stopped before it was spoken ({reason}): {sentence}")
    print(f"Model cost: ${spend.usd:.4f}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("task")
    parser.add_argument("--name", default="")
    parser.add_argument("--type", choices=["friend", "other"], default="other")
    parser.add_argument("--lang", choices=["sv", "en"], default="sv")
    parser.add_argument("--model", help="conversation model to try instead of the configured one")
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()
