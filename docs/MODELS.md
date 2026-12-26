# Models

Each role has its own model, set in [`harness.toml`](../harness.toml): the `worker` writes the code and the research
answers, the `reviewer` reviews them, the `screener` looks for planted instructions in what tools return (off by
default, see [HARNESS.md](HARNESS.md#untrusted-text)), the `judge` grades research answers in an eval, and the
`improver` proposes better versions of the harness. A role without its own `[models.<role>]` table uses the
worker's. Local Ollama is the default and costs nothing.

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

`harness ping` asks the worker's model, and that of every other role with its own table, to call a small tool. It
prints one line per role and fails if any of them fails:

```
worker · ollama · harness-coder: ✓
reviewer · anthropic · <model id>: ✗ anthropic model '<model id>' needs an API key: set ANTHROPIC_API_KEY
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

## Claude

Claude models think before they answer, and their API is strict about what it accepts, so they need other settings
than a small local model:

```toml
[models.worker]
provider = "anthropic"
model = "claude-opus-5-6"
effort = "medium"        # how much it thinks: low, medium, high, xhigh or max
max_tokens = 16000       # thinking counts, and the default of 1,500 would cut replies off

[prices."claude-opus-5-6"]   # check the provider's current prices
input = 4.0
output = 20.0
cache_read = 0.2
cache_write = 5.0

[harness]                # change these in the table that is there
context_tokens = 200000
max_dollars = 0.5        # see "Spending limit"
```

- `temperature` is not sent: the API refuses it.
- The model gets its whole history back unchanged. Its thinking is part of that, and the API refuses thinking whose
  conversation was changed. So `TrimHistory` does nothing here, and the handoff note is asked in the same conversation.
- A request that the model refuses ends the session as `model_error`.

**API credits of a Claude plan.** Some plans include
[monthly API credits](https://support.claude.com/en/articles/17154008-monthly-api-credits-for-max-ultra-and-team-plans).
Link a Console organization to the plan and create the API key there. When the credits are used up, requests fail
until the next ones arrive, unless that organization has bought credits or turned on auto-reload. The sign-in of
Claude Code is no API key and does not work here.

## Prices

Every model call is recorded in the trace with its model, tokens and dollars, and `harness trace` shows the total,
without the judge's, which is on its own line. The dollars come from, in this order:

1. $0 for Ollama;
2. what the provider reports for the call. OpenRouter does; if you use your own provider key there, this may be only
   OpenRouter's fee;
3. the `[prices]` table in `harness.toml`, in dollars per million input and output tokens. The key is the model id
   from the model's table. You keep it current:

   ```toml
   [prices."<model id>"]
   input = <dollars>    # fill in the provider's current prices
   output = <dollars>
   cache_read = <dollars>    # optional: input read from the provider's prompt cache
   cache_write = <dollars>   # optional: input written to it
   ```

A model that none of these covers has an unknown cost, not $0, and so has a reply from which the provider left out the
token counts. The total then says how many calls it leaves out. A local server on `openai-compatible` needs a table
with zeros to count as $0.

Without `cache_read` and `cache_write`, the table counts cached input tokens at the full input price. Anthropic charges
less for reading its prompt cache and more for writing it. The provider's bill is the real number in any case.

### Spending limit

`max_dollars` in the `[harness]` table of `harness.toml` limits what one feature may cost. It is off by default.
The part `Budget` keeps it, so that has to be in `parts`.

- **Every model call counts:** the worker's, the reviewer's, the screener's and those for handoff notes, over all
  attempts and sessions of the feature, also after `--resume`. The next feature starts at $0. Only the calls of a
  session that ends because the harness is killed or the computer goes down are not counted.
- **The harness looks before each call of the worker.** Once the limit is reached the feature stops as `max_dollars`
  and its changes are discarded, as with `max_steps`, but it gets no second attempt. A call's cost is only known
  afterwards, so the last one can go over the limit, and so can what directly follows it: a review, or the screener's
  calls for the results of all the tools that this last reply asked for, one per 6,000 bytes. Finished work that
  passes that review still counts as done. No handoff note is asked for once the limit is reached.
- **A call of unknown cost stops the feature too,** before the worker's next call: a limit cannot be kept without
  knowing the costs. Add the model to `[prices]` first. A call that fails brings no reply and so no cost to count.
- **With your own provider key on OpenRouter** the cost it reports may be only its fee (see above). The limit then
  counts too little: set a limit at that provider as well.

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

Free hosted tiers allow a few requests per minute and a daily cap, and an eval makes hundreds of requests. The limit is one for all runs of `harness eval --workers N`. Two settings in a `[models.<role>]` table keep a run alive:

```toml
requests_per_minute = 20   # space requests out to stay under the per-minute limit (default: no spacing)
max_wait_s = 120           # longest wait for a limit to reset (default: 120)
```

When the provider answers 429, the harness waits as long as its `Retry-After` header asks, or backs off from 5 seconds up to 80, retrying up to five times. If the provider asks to wait longer than `max_wait_s`, usually because the daily cap is used up, the job pauses instead of failing the feature: no attempt is counted, and `harness run WORKSPACE --resume` continues later. `harness eval` stops and writes the results of the runs it finished.
