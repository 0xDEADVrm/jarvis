# J.A.R.V.I.S. — your personal AI, on every device

**Free by default.** One small server you run once on a computer you already own. It runs a free AI model locally through Ollama, so there's no subscription, and your chats never leave your machine. A Claude API key is an optional paid upgrade. Every device talks to it, so **chats and memory are shared**: start on your iPhone, carry on from your laptop, look at the result on the TV.

| Device | How it connects |
|---|---|
| iPhone / iPad | Web app added to your Home Screen (full screen, mic, camera) **plus** Siri ("Hey Siri, Jarvis") |
| Apple Watch, CarPlay, HomePod, AirPods | Siri Shortcut → `/api/ask` |
| Mac / Windows / Linux | Browser or installed app (Chrome/Edge: ⋮ → *Install Jarvis*), plus the `jarvis` terminal command |
| Android phone | Browser → *Add to Home screen* |
| Smart TV (Android/Google TV, Fire TV, LG webOS, Samsung Tizen) | TV browser → your Jarvis address. TV mode turns on by itself: large text, works with the remote's arrow keys |
| Apple TV / any TV | AirPlay or cast your phone/laptop screen |

[![tests](../../actions/workflows/ci.yml/badge.svg)](../../actions/workflows/ci.yml)

**What it can do:** streaming answers from a free local model (or Claude Opus 5.5) · live **web search** and page reading with sources · **long-term memory** across all devices ("remember that my mum's birthday is 4 May") · photo questions (snap with the camera) · voice in and out · hands-free **"Jarvis, …"** wake word · chat history synced everywhere.

**About "uncensored":** Jarvis is set up to be blunt and adult: no lecturing, no stacks of disclaimers, and it talks openly about medicine, drugs and harm reduction, sex, law, money, politics, security and dark humour. It still won't help with clearly illegal or seriously harmful things. No system prompt can remove the safety training built into a model; this one just stops the needless caution on top. Open-weight local models are generally less cautious than Claude, and you can choose any model Ollama offers.

## Free mode vs Claude

| | Free (Ollama, default) | Claude (optional) |
|---|---|---|
| Cost | $0 | Pay per use, a few dollars a month for casual use |
| Privacy | Chats stay on your computer; only web searches go out | Questions are sent to Anthropic |
| Quality | Good for everyday questions; weaker at hard reasoning, long tasks and accuracy | Much stronger |
| Web search | Free DuckDuckGo search (or your own SearXNG) | Anthropic's built-in search |
| Speed | Depends on your computer (see below) | Fast |

Both can be on at once: the app gets a picker for new chats, and each chat remembers which AI it uses.

**What computer you need for free mode** (Jarvis itself is tiny; the model is what needs power):

| Your computer | Suggested model (`JARVIS_OLLAMA_MODEL`) | Experience |
|---|---|---|
| Apple Silicon Mac (M1 or newer), 16 GB+ | `qwen3:8b` (set `JARVIS_OLLAMA_THINK=false`) or `llama3.1:8b` | Good, fine for Siri |
| PC with NVIDIA GPU, 8 GB+ VRAM | `qwen3:8b` or `llama3.1:8b` | Good |
| PC/Mac with 24 GB+ GPU or unified memory | `qwen3:14b` / `mistral-small` | Better answers |
| Laptop, 8–16 GB, no GPU | `llama3.2:3b` | Usable, slow; Siri may time out on long answers |

The model must support **tool calling** to search the web and use memory. For photo questions, use a vision model such as `qwen2.5vl`.

---

## 1. Set it up (about 10 minutes)

**1. Install the free AI:** download Ollama from https://ollama.com, then:
```bash
ollama pull llama3.1:8b
```

**2. Configure Jarvis:**
```bash
cd jarvis
cp .env.example .env        # then edit .env: set a long JARVIS_PASSWORD (and TZ, your city)
```
Optional: add `ANTHROPIC_API_KEY` from https://platform.claude.com to also enable Claude.

**Option A: Docker (recommended, restarts by itself)**
```bash
docker compose up -d --build
```
This talks to Ollama running natively on the same computer, which is best on a Mac because it can use the GPU. To run Ollama in Docker too (Linux/Windows): `OLLAMA_URL=http://ollama:11434 docker compose --profile local up -d`, then `docker compose exec ollama ollama pull llama3.1:8b`.

**Option B: plain Python 3.10+**
```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
set -a; . ./.env; set +a
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open `http://localhost:8000`, enter your access code, and you're in.

## 2. Use it everywhere, even away from home

Microphones and installable apps only work over **HTTPS**, and you don't want Jarvis open to the whole internet. The simplest safe way is **Tailscale** (free for personal use):

1. Install Tailscale on the Jarvis server and on your iPhone, laptop and so on, all signed in to the same account.
2. On the server: `tailscale serve --bg 8000`
3. Jarvis is now at `https://<server-name>.<your-tailnet>.ts.net`, with a real certificate, from anywhere you have signal, and only your own devices can reach it.

*(Other options: Cloudflare Tunnel with Cloudflare Access in front, or a VPS with Caddy for automatic HTTPS. Either way, keep a strong `JARVIS_PASSWORD`.)*

For a TV without Tailscale, use the server's local address on your home Wi-Fi (`http://192.168.x.x:8000`). Text chat works; the TV's browser may block the mic over plain HTTP.

## 3. Install on each device

**iPhone / iPad:** open your Jarvis address in **Safari** → Share → **Add to Home Screen**. Tap 🔊 once to allow spoken replies. Tap 🎤 to talk. If Apple's speech recognition doesn't start inside the Home Screen app, use the 🎤 dictation key on the keyboard; it works everywhere.

**Mac / PC:** open the address in Chrome or Edge → address bar → *Install*. Turn on 👂 for hands-free mode: just say *"Jarvis, what's the weather in Paris?"*

**TV:** open the address in the TV's browser and bookmark it. Add `?tv=1` to force TV mode.

### Siri: "Hey Siri, Jarvis" (iPhone, iPad, Watch, CarPlay, AirPods, Mac)

Say **"Hey Siri, Jarvis"**, ask your question, and keep going. Jarvis answers out loud, then listens again, so you can ask follow-ups like a normal conversation. Say *"thanks"*, *"stop"*, *"goodbye"*, or nothing, to finish. Every Siri conversation also appears in the app under 🎙, so you can carry on reading it on your phone or laptop.

Open the app and tap **🎙 Siri**. It shows both setup options with your address and token already filled in, ready to copy.

**Option 1: automatic (needs a Mac signed in to the same Apple ID).** Copy the command from the 🎙 Siri panel into Terminal on the Mac. It looks like this:
```bash
curl -fsSLO https://<your-jarvis-address>/siri/install-on-mac.sh && bash install-on-mac.sh https://<your-jarvis-address> <device token>
```
It downloads a shortcut your server builds, signs it with macOS's `shortcuts sign` (Apple only imports signed shortcut files), and opens it. Click **Add Shortcut**, and iCloud copies it to your iPhone, iPad and Watch.

**Option 2: build it on the iPhone (about 3 minutes).** In **Shortcuts**, make a shortcut named **Jarvis**:

1. **Repeat** 25 times, with steps 2–6 inside it
2. **Dictate Text**, with Stop Listening set to *After Pause*
3. **Get Contents of URL**: `https://<your-jarvis-address>/api/siri`, method **POST**, header `Authorization` = `Bearer <device token>`, Request Body **JSON** with key `q` = *Dictated Text*
4. **Get Dictionary Value** `reply` from *Contents of URL*, then **Speak Text** *Dictionary Value*
5. **Get Dictionary Value** `done` from *Contents of URL*
6. **If** *Dictionary Value* **is** `yes` → **Stop This Shortcut**

**Extras:** assign Jarvis to the **Action Button** (iPhone 15 Pro and later) or **Back Tap** (Settings → Accessibility → Touch), and turn on *Show on Apple Watch* in the shortcut's settings. In the car, "Hey Siri, Jarvis" works through CarPlay.

**How the voice side behaves:** spoken answers are kept to one to three sentences unless you ask for more, with no links or formatting read aloud. Voice requests use `JARVIS_VOICE_EFFORT` (default `low`) so Siri gets a fast answer. If a question needs longer than Siri will wait (about 45 seconds, `JARVIS_SIRI_TIMEOUT`), Siri tells you, Jarvis keeps working, and the full answer appears in the app. Follow-ups within 15 minutes continue the same conversation.

**API**, for other voice assistants and automations: `POST /api/siri` with JSON `{"q": "...", "new": false}` returns `{"reply": "...", "done": "yes" | "no", "conversation_id": "..."}`. `POST /api/ask` returns the answer as plain text.

### ☀️ Morning briefing (Jarvis speaks first)

When you stop your iPhone alarm, Jarvis greets you and gives a briefing of about 45 seconds: weather, your calendar, your reminders, and the news that matters to you (it uses what it remembers about you). Afterwards it keeps listening, so you can say "tell me more about that second story" or "move my dentist reminder to Friday".

1. Get the **Good Morning** shortcut. The Mac command in the 🎙 Siri panel installs it together with Jarvis, or you can build it by hand from the steps in that panel.
2. On the iPhone: **Shortcuts → Automation → + → Alarm → Is Stopped → Run Immediately → Run Shortcut → Good Morning.**
3. The first time, allow access to Calendar, Reminders and Location.

In `.env`, set `TZ` (your time zone), `JARVIS_LOCATION` (your city) and `JARVIS_BRIEFING_PREP` (e.g. `06:30`). At that time each day the server gathers weather and news in advance, so the briefing starts instantly. The **☀️ Briefing** button in the app gives you the same briefing on any device. Calendar and reminders come only from the iPhone shortcut.

Cost: the daily gathering is one low-effort research call with a few web searches, roughly a few cents a day.

### Terminal (any computer)
```bash
cp cli/jarvis /usr/local/bin/
export JARVIS_URL=https://<your-jarvis-address> JARVIS_TOKEN=<device token>
jarvis "summarise the pros and cons of a Roth IRA"
git diff | jarvis "review this diff"
```

## Settings (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `JARVIS_PASSWORD` | — | Access code for the app. Changing it signs out every device and issues a new token |
| `JARVIS_OLLAMA_MODEL` | `llama3.1:8b` | Free local model (must support tool calling) |
| `OLLAMA_URL` | `http://localhost:11434` | Where Ollama runs (Docker Compose points it at the host) |
| `JARVIS_OLLAMA_CTX` | `16384` | Local model's context window in tokens |
| `JARVIS_OLLAMA_THINK` | — | `false` makes thinking models like qwen3 answer faster |
| `SEARXNG_URL` | — | Your own SearXNG for search, instead of DuckDuckGo |
| `ANTHROPIC_API_KEY` | — | Optional: enables Claude |
| `JARVIS_PROVIDER` | `auto` | `auto` (Claude if a key is set, else local), `claude` or `ollama` |
| `JARVIS_OWNER_NAME` | — | Your name, so Jarvis knows who it's talking to |
| `JARVIS_MODEL` | `claude-opus-5-5` | Claude model |
| `JARVIS_EFFORT` | `medium` | How hard Claude thinks in the app: `low` (fastest, cheapest) … `max` |
| `JARVIS_VOICE_EFFORT` | `low` | Same, for Siri and other voice requests |
| `JARVIS_SIRI_TIMEOUT` | `45` | Seconds before Siri gets a "still working" reply |
| `TZ` | UTC | Your time zone, e.g. `Asia/Kolkata` |
| `JARVIS_LOCATION` | — | City for the briefing's weather |
| `JARVIS_BRIEFING_PREP` | — | Daily time to gather the briefing in advance, e.g. `06:30` |

## Privacy and security

- Everything (chats, memories) is stored in `data/jarvis.db` on **your** server. Back up that file to keep your history.
- In free mode, questions are answered on your own computer. Only web searches (DuckDuckGo, or your SearXNG) and pages Jarvis reads go out.
- In Claude mode, questions are sent to Anthropic's API to be answered.
- Page reading for the local model refuses private and local addresses (your router, `localhost`, cloud metadata), so a malicious web page can't steer Jarvis into your home network.
- Treat the device token like a password. Changing `JARVIS_PASSWORD` invalidates it.
- Don't expose port 8000 directly to the internet. Use Tailscale or a protected tunnel.

## Files

```
app/main.py          Web API: auth, chat streaming, Siri, briefing, history, memory
app/agent.py         Turns, Siri voice sessions, morning briefing
app/providers/       ollama.py (free, local) and claude.py (optional)
app/tools.py         Free web search, safe page reading, memory tools
app/store.py         SQLite storage
app/persona.py       Jarvis's personality and prompts
app/siri_shortcut.py Builds the Siri Shortcut files with your address and token filled in
siri/                Mac script that signs and installs the shortcuts
tests/               Test suite with fake Claude and Ollama servers (python -m pytest)
static/              Installable web app: chat UI, voice, wake word, TV mode, offline shell
cli/jarvis           Terminal client
Dockerfile, docker-compose.yml, .env.example
```

## Development

```bash
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -q
```
The tests use fake Claude and Ollama servers, so they need no API key, GPU or internet. GitHub Actions runs them on every push.
