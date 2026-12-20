# FactCheck

FactCheck is a local web app for fact-checking social media videos, written or image posts, and recorded conversations. Paste a **TikTok, Instagram, X/Twitter, YouTube or Facebook** link, or record a call, and it:

1. downloads the audio (yt-dlp, then ffmpeg converts it to 16 kHz mono WAV),
2. transcribes it **locally** with speaker labels (WhisperX `large-v3-turbo` with pyannote diarization, on the GPU),
3. extracts the claims each speaker makes (LLM, strict JSON),
4. shows them in an overview next to the transcript, with click-to-seek audio,
5. checks each claim **on demand** with any configured local or remote LLM. Each check works in four steps:
   - the LLM writes the search queries,
   - the app searches the web (SearXNG/Tavily) and the Google Fact Check API,
   - it reads the top pages,
   - the LLM gives a verdict with numbered citations.

   Citations that don't match a retrieved source are discarded. You can check the same claim with several models and compare the results.

```
backend/   FastAPI + SQLite (data/factcheck.db) + worker threads
  app/pipeline/  download.py · post.py · transcribe.py · claims.py · check.py
  app/llm/       lmstudio.py · openai_compat.py (Groq, Gemini, OpenRouter, Mistral, Cerebras, …) · ollama.py
  app/search/    searxng.py · tavily.py · factcheck_api.py · fetch.py
  app/prompts/   extract_claims.md · search_queries.md · verdict.md   ← tune these
frontend/  React + Vite + Tailwind
```

**Posts without a video** (text, images, carousels) skip steps 1 and 2: the app saves the post's text and images, and the model set as `llm.vision` in `config.yaml` writes down what the images say. It must be a model that accepts images (default: LM Studio `qwen/qwen3-vl-8b`). If an image can't be read, the job still finishes with the text and shows a warning. A carousel that mixes images and videos may be read as images only.

**Recording a conversation:** click **Record** in the header and choose microphone, computer audio (the other side of a call) or both. For computer audio, the browser asks what to share: pick your entire screen and turn on system audio. This needs Chrome or Edge on Windows; only the sound is recorded. **Check so far** sends what was said until now and keeps recording, so you can check claims during the call. Until you send it, a recording exists only in the browser tab. In many countries, including Germany, recording a conversation without everyone's consent is illegal.

## Quick start with Docker (recommended)

Requirements: Docker Desktop with the WSL2 backend and NVIDIA GPU support (a current NVIDIA driver is enough on Windows). For local models, **LM Studio** runs on Windows itself, outside Docker: start its server on port 1234 (Developer tab, or `lms server start`).

```powershell
copy .env.example .env        # add API keys / HF_TOKEN (all optional)
docker compose up -d --build  # first build downloads ~6 GB (PyTorch/CUDA) - takes a while
```

Then open **http://localhost:8000**.

| Service | What it runs | Port on your machine |
|---|---|---|
| `app` | FastAPI backend, built UI, WhisperX on the GPU, ffmpeg, yt-dlp | 127.0.0.1:8000 |
| `searxng` | web search | 127.0.0.1:8888 (only for debugging) |
| *(host)* LM Studio | your local LLMs; the app reaches it at `host.docker.internal:1234` | 1234 |

- Data persists in Docker volumes: `factcheck-data` (database and audio) and `model-cache` (Whisper and pyannote models). LLM models stay in LM Studio's own folder, so nothing is downloaded twice.
- If the app can't reach LM Studio from Docker, turn on **Serve on Local Network** in LM Studio's server settings.
- The project folder is mounted read-only at `/app/host`:
  - a `config.yaml` in the project root is picked up automatically,
  - a `cookies.txt` there can be used by setting `YTDLP_COOKIES_FILE=/app/host/cookies.txt` in `.env`.
- Inside Docker the LM Studio and SearXNG URLs are set by compose (`LMSTUDIO_URL`, `SEARXNG_URL`), so the same `config.yaml` works natively and in Docker.
- `cookies_from_browser` does not work inside Docker because the container has no browser; use a cookies file instead.
- Before each transcription, the worker unloads LM Studio models from VRAM so WhisperX has room on the 16 GB card (`unload_before_transcribe: false` turns this off). The next check loads the model again with a 16k context.
- After changing code, `docker compose up -d --build app` rebuilds; the dependency layer stays cached.

## Native setup (Windows, without Docker)

```powershell
# 1. System tools
winget install Gyan.FFmpeg          # required for audio conversion (open a new terminal afterwards)
lms server start                    # LM Studio's local server (port 1234); the UI lists its downloaded LLMs

# 2. Config
copy config.example.yaml config.yaml
copy .env.example .env               # add the API keys you have (all optional)

# 3. Backend (core + GPU speech-to-text)
cd backend
uv sync --extra stt                  # pulls PyTorch cu128 (needed for RTX 50-series / Blackwell)
uv run python -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_device_capability())"  # expect True (12, 0)

# 4. Web search (free, self-hosted) - only the searxng service from the compose file
cd ..
docker compose up -d searxng         # http://localhost:8888, JSON API enabled via searxng/settings.yml

# 5. Frontend
cd frontend
npm install
```

**Speaker diarization** needs a Hugging Face token (`HF_TOKEN` in `.env`; with Docker, a Windows environment variable is ignored). You also have to accept the terms of [pyannote/speaker-diarization-community-1](https://huggingface.co/pyannote/speaker-diarization-community-1) once on the website. Without the token you still get a transcript, just without speaker labels.

**Instagram / TikTok** often need a logged-in session. Set `download.cookies_from_browser: firefox` in `config.yaml`, or point `cookies_file` to an exported `cookies.txt`. Chrome's cookie encryption blocks external readers, which is why Firefox is recommended. Keep yt-dlp updated (`uv lock --upgrade-package yt-dlp`) because the platform extractors break regularly.

## Run

```powershell
# terminal 1
cd backend;  uv run uvicorn app.main:app --port 8000
# terminal 2
cd frontend; npm run dev             # http://localhost:5173
```

Alternatively, run `npm run build` once; the backend then serves the UI at http://localhost:8000.

The **Settings** page shows what is working: ffmpeg, WhisperX, GPU, HF token, search, and each LLM provider.

## Tests

```powershell
cd backend; uv run pytest
```

The tests mock all HTTP and LLM calls. They cover URL/platform detection, JSON parsing and retries, provider HTTP behaviour, claim de-duplication, citation mapping and the API routes.

## Free LLM options for fact-checking (researched Nov 2026)

Free tiers change often, so check each vendor's pricing page before relying on these numbers. Every remote provider below is reached through the same OpenAI-compatible client; to add one, add a block under `llm.providers` in `config.yaml`.

| Option | Type | Free allowance | Notes for fact-checking |
|---|---|---|---|
| **LM Studio · qwen/qwen3-8b** | local | unlimited; ~6 GB VRAM with a 16k context | **Default.** Already installed; good German and English; structured JSON output via `json_schema`. |
| **LM Studio · gemma-3-27b-it** | local | unlimited; larger than 16 GB, so it partly runs on the CPU | Stronger verdicts, but slow. Pick it in the UI for a second opinion. |
| Ollama · gpt-oss:20b | local | unlimited; ~14 GB VRAM | Alternative local server (commented out in `config.example.yaml`). |
| **Groq** | remote | ~30 req/min, ~1,000 req/day, ~200K tokens/day per model | **Best free remote option.** Very fast; hosts `openai/gpt-oss-120b`, which is much stronger than local 20B models for verdicts. One check uses ~2 requests. |
| **Google Gemini (AI Studio)** | remote | free tier exists, but limits are only shown in the AI Studio console | Strong multilingual model. Free-tier prompts may be used for training. *Grounding with Google Search* is mostly **not** free on the API, so this app uses its own search. |
| **OpenRouter `:free` models** | remote | 20 req/min, 50 req/day (1,000/day after a one-time $10 credit purchase) | Good for comparing many models; free models change frequently. |
| **Mistral (Experiment tier)** | remote | large free allowance, but you must opt in to data training | EU-based, good German. |
| **Cerebras** | remote | now mostly a trial credit rather than a permanent free tier | Very fast; optional. |

**Recommended setup:**
- Use local LM Studio `qwen/qwen3-8b` for claim extraction: it has no limits and keeps transcripts on your machine.
- Use **Groq `openai/gpt-oss-120b`** as the default checker.
- Use Gemini or Mistral as second opinions.

### Evidence sources

| Source | Cost | Notes |
|---|---|---|
| **SearXNG** (docker) | free, unlimited | Default. Metasearch over Google/Bing/DDG/…; set up in this repo's `docker-compose.yml`. |
| **Tavily** | ~1,000 credits/month free | Clean, LLM-ready snippets. Set `search.provider: tavily`. |
| **Google Fact Check Tools API** | free (API key) | Finds existing fact-checks (Correctiv, AFP, dpa, PolitiFact, …) via ClaimReview. Strongly recommended. |
| Exa / Brave | signup credit / ~$5 monthly credit | Not implemented. Add a `SearchProvider` in `app/search/` if needed. |

**Caveat:** LLM verdicts are a research aid, not a ruling. Always open the cited sources. A verdict with no matching citation is automatically capped at 30 % confidence and flagged.
