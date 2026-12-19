# Choosing models and providers

Owen works with OpenRouter out of the box: one key gives it every model it needs. You can also use your own key
from DeepSeek, Anthropic, OpenAI, Groq, Google Gemini or Mistral, any other OpenAI-compatible service, or free
local models through Ollama.

## The easy way: the Control Center

1. Open the Control Center (double-click Owen's tray icon, or say "open your settings") and go to **AI models**.
2. Scroll to **Your own providers** and pick the provider from the list. Its address is filled in for you.
3. Click **Get a key**: the provider's page opens. Make a key there and paste it into **API key**.
   (Ollama runs on your PC and needs no key.)
4. Click **Test and save**. Owen asks the provider for its list of models (free). If it works, the provider is
   saved: the address in the settings, the key only in `.env`.
5. Pick a **Model** from the list and its job (**Fast**, **Smart**, **Vision** or **Screen control**), then click
   **Use this model**. Owen uses it from the next request; no restart.

To go back to OpenRouter, type the old model name (for example `meta/muse-ember-1.1`) in the box at the top of the
page and click **Save**.

If the test fails, the message says why: a wrong or inactive key, a wrong address, or Ollama not running.

The rest of this page explains what happens underneath, and how to do it by hand.

## How Owen picks a model

Owen never chooses a provider by itself. Each kind of job has one model, set under `llm: routes:`:

| Job | What it does | Needs |
|---|---|---|
| `fast` | everyday chat and simple tasks, with tools | tool calling |
| `smart` | hard questions; Owen moves up to it when `fast` is not enough | tool calling |
| `vision` | describes the screen | images |
| `control` | looks at the screen and clicks and types, step by step | images and tool calling |
| `ears` | hears your voice when live hearing fails | audio input |

The start of the model's name says which service runs it:

- `meta/muse-ember-1.1`: no prefix, so **OpenRouter**.
- `ollama:llama3.2`: the `ollama:` prefix, so **Ollama** on your PC.
- `deepseek:deepseek-chat`: the `deepseek:` prefix, so **DeepSeek**, once it is listed under `providers:`.

If a model fails (error, timeout), Owen tries the models under `llm: fallback:` in order.

## Adding a provider by hand

Any service with an **OpenAI-compatible** API works. Edit `config.yaml` (installed:
`%LOCALAPPDATA%\Programs\Owen\config.yaml`; from source, `config.local.yaml`), then restart Owen. Three steps:

**1. List it under `llm: providers:`** with its address and a key taken from `.env`:

```yaml
llm:
  providers:
    openrouter:
      base_url: https://openrouter.ai/api/v1
      api_key: ${OPENROUTER_API_KEY}
    deepseek:
      base_url: https://api.deepseek.com/v1
      api_key: ${DEEPSEEK_API_KEY}
    anthropic:
      base_url: https://api.anthropic.com/v1/
      api_key: ${ANTHROPIC_API_KEY}
    openai:
      base_url: https://api.openai.com/v1
      api_key: ${OPENAI_API_KEY}
    ollama:
      base_url: http://localhost:11434/v1
```

**2. Put the key in `.env`** (next to `config.yaml`). Never put a key in `config.yaml` itself.

```
DEEPSEEK_API_KEY=your-key
```

**3. Use its models in `routes:` and `fallback:`**, with the provider's name in front:

```yaml
  routes:
    fast: deepseek:deepseek-chat
    smart: anthropic:claude-sonnet-5-5
    vision: anthropic:claude-haiku-5-5
    control: anthropic:claude-haiku-5-5
    ears: xiaomi/mimo-v2.6-flash          # OpenRouter: neither DeepSeek nor Anthropic hears audio
  fallback:
    - deepseek:deepseek-chat
```

Model names change over time: copy the current ones from each provider's model list. The addresses above are
the providers' documented OpenAI-compatible endpoints; check their docs if one stops working.

## Example: free and offline with Ollama

1. Install [Ollama](https://ollama.com) and pull a model, for example `ollama pull llama3.2`
   (and a vision model such as `ollama pull llava` for the screen).
2. Set the routes:
   ```yaml
   routes:
     fast: ollama:llama3.2
     smart: ollama:llama3.2
     vision: ollama:llava
     control: ollama:llava
   fallback:
     - ollama:llama3.2
   ```
3. In `voice:`, set `cloud_ears: false`, so hearing stays on your PC (local Whisper).

Local models cost nothing, but they are slower and make more mistakes, especially with screen control.

## What only works through OpenRouter

- **Web search:** uses OpenRouter's search. Without an OpenRouter key, Owen falls back to DuckDuckGo, which works but
  sometimes blocks automated searches.
- **Cost reported by the provider:** for other providers, add their prices so the Control Center can show spending.
  The name is the model **without** the provider prefix, in US dollars per million tokens `[input, output]`:
  ```yaml
  prices:
    deepseek-chat: [0.27, 1.10]
  ```
- **Thinking settings** (how long a model thinks) are only sent to OpenRouter models.
- **Memory search** uses an OpenRouter embedding model (`embed_model`). Without OpenRouter, delete that line and
  Owen searches memory by keywords instead.

## Checking that it works

1. Start Owen in typed mode: `main.py --text` (from source), or talk to the installed Owen.
2. Ask something simple, then "what do you see on my screen".
3. A model that fails is logged in the console and `data/owen.log` as `model ... failed:` with the reason (wrong key,
   unknown model name); Owen then tries the fallback list. Each answer is recorded in `data/usage.jsonl` with the
   model that gave it, and the Control Center dashboard shows the spending.

Keys you add in the Control Center go into `.env` as `NAME_API_KEY` (for example `DEEPSEEK_API_KEY`).
