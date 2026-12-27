# Carlbot

A personal AI phone agent. You give it a task, it makes the call in Swedish or English, stays within your
instructions and reports back. It never says yes to anything on your behalf unless you have approved the exact terms.

> **Status: in development.** The conversation engine, the safety rules, the text simulator and the web app
> are in place. Real phone calls are not connected yet: for now you practise by playing the other person.

## How it works

1. You describe the task. Claude turns it into a **call brief**, and you approve it.
2. The **conversation engine** (`carlbot/engine.py`) talks to the other person. The simulator uses it now, and phone
   calls will use the same code.
3. Every sentence the model writes passes the **speech gate** (`carlbot/gate.py`) before it can be spoken.
4. You get a summary. Offers in it are copied from the call records, not written by a model.

## What code enforces

| Rule | How |
|---|---|
| No commitments | The gate stops sentences that accept, book or promise. A small model double-checks risky ones, and if that check fails the sentence is not spoken. |
| Approvals are exact | An approval is signed and tied to one offer's item, price, currency and conditions. It works once and expires. |
| Changed terms | Code reads the approved terms aloud first. Anything but a plain yes voids the approval. |
| Secret prices | Your target and maximum are never given to the model that talks. |
| Honesty | It never claims to be human or to be you. Invented figures and rival offers are stopped. |
| Dialling | Emergency, short, premium-rate and foreign numbers are blocked. One call at a time, limited redials, daily cap. |

## Try it

Needs Python 3.12 or later.

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
pytest                      # free, no network
cp .env.example .env        # then add your Anthropic API key
python -m carlbot.sim "Ring handlaren om Skoda Octavia och försök få ner priset. Mitt mål är 210 000 kr." --lang sv
python -m carlbot.bench claude-sonnet-5-5 claude-haiku-5-5   # compare speed
pytest -m live -s           # real models on both sides, costs a little
```

In the simulator you play both the person being called and the owner.

## Run the web app

Set `ANTHROPIC_API_KEY`, `OWNER_NAME`, `APPROVAL_SECRET` and `APP_PASSWORD` in `.env`, then:

```sh
mkdir -p data
docker compose up -d --build      # or without Docker: python -m carlbot.web
```

It listens on `127.0.0.1:8420` only. Put HTTPS in front of it, for example with a tunnel or a reverse proxy. Login needs
HTTPS, except on localhost. To move to another server, copy the folder, including `.env` and `data/`.

## Known limits

- Speed, measured in December 2026 on one server: the first sentence was ready after 1.5 s (median) with Claude Sonnet 5.5
  and 0.95 s with Claude Haiku 5.5. Sonnet is the default because its Swedish was better. Speech recognition and voice
  will add to this.
- The gate uses patterns plus a model check. It is strict and tested, but no filter for natural language is perfect.
  Sometimes it stops a harmless sentence and says that the owner has to decide.
- The EU AI Act has rules on telling people that they are talking to an AI. Check what applies to you.
  The engine can open calls with an AI introduction (`introduce_as_ai`).

## Privacy

Databases, contacts, briefs, transcripts, recordings and logs are ignored by git. All names and numbers in this
repository are made up, and phone numbers come from ranges reserved for fiction.

## License

MIT. See [LICENSE](LICENSE).
