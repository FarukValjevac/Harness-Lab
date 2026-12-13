# Models

Any server that speaks the OpenAI chat-completions API works. Local Ollama is the default; free hosted APIs are optional and let you try bigger models without a bigger machine. Change [`harness.toml`](../harness.toml) or set environment variables:

```sh
HARNESS_MODEL=qwen2.5-coder:7b uv run harness ping                                    # a bigger local model
HARNESS_PROVIDER=github HARNESS_MODEL=openai/gpt-4.1-mini GITHUB_TOKEN=$(gh auth token) uv run harness ping
HARNESS_PROVIDER=groq HARNESS_MODEL=<model id> GROQ_API_KEY=... uv run harness ping
```

| Provider | `provider` | API key variable | Free tier |
|---|---|---|---|
| [Ollama](https://ollama.com) (local) | `ollama` | none | Unlimited, on your machine |
| [GitHub Models](https://github.com/marketplace/models) | `github` | `GITHUB_TOKEN` | Every GitHub account |
| [Groq](https://console.groq.com) | `groq` | `GROQ_API_KEY` | No card needed |
| [OpenRouter](https://openrouter.ai) | `openrouter` | `OPENROUTER_API_KEY` | Model ids ending in `:free` |
| [Google Gemini](https://aistudio.google.com) | `gemini` | `GEMINI_API_KEY` | No card needed |
| Anything else (LM Studio, vLLM, ...) | `openai-compatible` | `api_key_env` | Set `base_url` |

Pick the model id from the provider's model list, and choose one that supports tool calling: the agent works only through tools. Free tiers come with per-minute and daily request limits that change often; the provider's console shows the current ones. Hosted models have far bigger context windows than a local 3B model, so raise `context_tokens` in `harness.toml` to match, or the harness hands off to a fresh session after a few thousand tokens.

## Context window

Ollama loads models with 4,096 tokens by default and silently drops the start of longer prompts, including the instructions. The harness hands off to a fresh session at 75% of `context_tokens`. To give the model more room, raise both:

```sh
launchctl setenv OLLAMA_CONTEXT_LENGTH 8192 && brew services restart ollama
# and in harness.toml: context_tokens = 8192
```

## Rate limits

Free hosted tiers allow a few requests per minute and a daily cap, and an eval makes hundreds of requests. Two settings in `[model]` keep a run alive:

```toml
requests_per_minute = 20   # space requests out to stay under the per-minute limit (default: no spacing)
max_wait_s = 120           # longest wait for a limit to reset (default: 120)
```

When the provider answers 429, the harness waits as long as its `Retry-After` header asks, or backs off from 5 seconds up to 80, retrying up to five times. If the provider asks to wait longer than `max_wait_s`, usually because the daily cap is used up, the job pauses instead of failing the feature: no attempt is counted, and `harness run WORKSPACE --resume` continues later. `harness eval` stops and writes the results of the runs it finished.
