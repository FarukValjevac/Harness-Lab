# Models

Each role has its own model, set in [`harness.toml`](../harness.toml): the `worker` writes the code and the research
answers, the `reviewer` reviews them, and later phases add the `judge`, the `screener` and the `improver`. A role
without its own `[models.<role>]` table uses the worker's. Local Ollama is the default and costs nothing. Until the
agent loop moves to LangChain ([#82](https://github.com/FarukValjevac/Harness-Lab/issues/82)), every role runs on
the worker's model.

```toml
[models.worker]
provider = "ollama"
model = "harness-coder"

[models.reviewer]
provider = "anthropic"
model = "<model id>"
```

The `HARNESS_PROVIDER`, `HARNESS_MODEL` and `HARNESS_BASE_URL` environment variables override the worker:

```sh
HARNESS_MODEL=qwen2.5-coder:7b uv run harness ping                                    # a bigger local model
HARNESS_PROVIDER=openrouter HARNESS_MODEL=<model id> OPENROUTER_API_KEY=... uv run harness ping
```

| Provider | `provider` | API key variable | Notes |
|---|---|---|---|
| [Ollama](https://ollama.com) (local) | `ollama` | none | Free, on your machine |
| [Anthropic](https://platform.claude.com) | `anthropic` | `ANTHROPIC_API_KEY` | The system prompt is cached |
| [OpenRouter](https://openrouter.ai) | `openrouter` | `OPENROUTER_API_KEY` | Many models; ids ending in `:free` cost nothing |
| Any other OpenAI-compatible server | `openai-compatible` | `api_key_env` | Set `base_url` |

`openai-compatible` covers LM Studio, vLLM and hosted APIs such as GitHub Models
(`base_url = "https://models.github.ai/inference"`, `api_key_env = "GITHUB_TOKEN"`) or Groq
(`base_url = "https://api.groq.com/openai/v1"`, `api_key_env = "GROQ_API_KEY"`). Keys are read from the environment
only, never from `harness.toml`.

Pick the model id from the provider's model list, and choose one that supports tool calling: the agent works only through tools. Free tiers come with per-minute and daily request limits that change often; the provider's console shows the current ones. Hosted models have far bigger context windows than a local 3B model, so raise `context_tokens` in `harness.toml` to match, or the harness hands off to a fresh session after a few thousand tokens.

## Context window

Ollama loads models with 4,096 tokens by default and silently drops the start of longer prompts, including the instructions. The harness hands off to a fresh session at 75% of `context_tokens`. To give the model more room, raise both:

```sh
# Mac
launchctl setenv OLLAMA_CONTEXT_LENGTH 8192 && brew services restart ollama

# Linux with systemd
sudo mkdir -p /etc/systemd/system/ollama.service.d
printf '[Service]\nEnvironment="OLLAMA_CONTEXT_LENGTH=8192"\n' | sudo tee /etc/systemd/system/ollama.service.d/context.conf
sudo systemctl daemon-reload && sudo systemctl restart ollama

# and in harness.toml: context_tokens = 8192
```

## Rate limits

Free hosted tiers allow a few requests per minute and a daily cap, and an eval makes hundreds of requests. Two settings in a `[models.<role>]` table keep a run alive:

```toml
requests_per_minute = 20   # space requests out to stay under the per-minute limit (default: no spacing)
max_wait_s = 120           # longest wait for a limit to reset (default: 120)
```

When the provider answers 429, the harness waits as long as its `Retry-After` header asks, or backs off from 5 seconds up to 80, retrying up to five times. If the provider asks to wait longer than `max_wait_s`, usually because the daily cap is used up, the job pauses instead of failing the feature: no attempt is counted, and `harness run WORKSPACE --resume` continues later. `harness eval` stops and writes the results of the runs it finished.
