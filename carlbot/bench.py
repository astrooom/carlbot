"""Compare conversation models on speed: time until the first full sentence is ready to be spoken.

  python -m carlbot.bench claude-sonnet-5-5 claude-haiku-5-5
"""

from __future__ import annotations

import asyncio
import statistics
import sys
import time

from .brief import CallBrief, PriceLimits
from .config import Settings
from .engine import split_sentences
from .llm import Claude, Spend
from .prompts import TOOLS, conversation_prompt

LINES = ["Testbilar, hej!", "Ja, den finns kvar. Vad vill du veta?", "Den har gått 8 200 mil.",
         "Nej, den är inte krockad.", "Vinterdäck ingår.", "När vill ni komma och titta?"]


async def measure(name: str, rounds: int = 3) -> None:
    spend, model = Spend(), None
    model = Claude(name, spend)
    brief = CallBrief(goal="Fråga om Skoda Octavia och försök få ner priset.", price=PriceLimits())
    system, times, samples = conversation_prompt(brief, "Kim"), [], []
    for _ in range(rounds):
        messages: list[dict] = []
        for text in LINES:
            messages.append({"role": "user", "content": f"<other_person>{text}</other_person>"})
            started, first, said = time.monotonic(), None, ""
            async for part in model.stream(system, messages, TOOLS):
                if isinstance(part, str):
                    said += part
                    if first is None and split_sentences(said + " ")[0]:
                        first = time.monotonic() - started
            times.append(first or time.monotonic() - started)
            samples.append(said.strip())
            messages.append({"role": "assistant", "content": said.strip() or "Okej."})
    times.sort()
    print(f"\n{name}: median {statistics.median(times):.2f}s, 90% under {times[int(len(times) * 0.9)]:.2f}s, "
          f"${spend.usd:.4f} for {len(times)} replies")
    for heard, said in zip(LINES, samples, strict=False):
        print(f"  {heard}  ->  {said}")


async def main() -> None:
    settings = Settings.from_env()
    for name in sys.argv[1:] or [settings.conversation_model]:
        await measure(name)


if __name__ == "__main__":
    asyncio.run(main())
