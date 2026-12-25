# The harness

How harness-lab works: what each part does and where its code is. What steers, checks or limits the agent is a
LangChain middleware in [`parts/`](../src/harness/parts) (see [V2_SPEC.md](V2_SPEC.md)).

> **Agent = model + harness.** The model writes the code. The harness decides what the model sees, what it may do,
> how its work is checked, and what happens when it goes wrong.

```mermaid
flowchart LR
    T[Task spec] --> S[Session]
    G["Guides<br/>AGENTS.md map · docs on request"] --> S
    S <--> L["Agent loop<br/>model ↔ tools"]
    L <--> Tools["Tools<br/>files · search · sandboxed commands · web"]
    L -- "I'm done" --> C{"Checks<br/>ruff · mypy · pytest · imports · citations"}
    C -- fail: report --> L
    C -- pass --> R{"Reviewer<br/>rubric, no tools"}
    R -- reject: reasons --> L
    R -- approve --> J["Job<br/>commit · mark passed · progress note"]
    L -- context full --> H[Handoff note] --> S
    L -. every event .-> Tr[Trace] --> E[Evals · lessons]
```

| Part | What it does | Code |
|---|---|---|
| **Agent loop** | Model ↔ tools until a final answer or a limit on steps, time or dollars. Stops loops of the same failing call, repairs tool calls that small models write wrong. | [`agent.py`](../src/harness/agent.py), [`parts/loop_breaker.py`](../src/harness/parts/loop_breaker.py), [`parts/budget.py`](../src/harness/parts/budget.py), [`parts/tool_repair.py`](../src/harness/parts/tool_repair.py) |
| **Tools** | File and search tools locked to the workspace; commands only from an allowlist, in a Docker container without network; Wikipedia search and page fetching that refuses local addresses. | [`tools/`](../src/harness/tools) |
| **Guides** | A short `AGENTS.md` map in the prompt, longer docs only on request, validated task specs. Guides that lead outside the workspace count as absent. | [`parts/guides.py`](../src/harness/parts/guides.py), [`task.py`](../src/harness/task.py) |
| **Checks** | ruff, mypy, pytest and architecture rules run when the agent says it is done; failures go back as a short report. Fast checks also run after every edit. | [`parts/check_gate.py`](../src/harness/parts/check_gate.py), [`checks.py`](../src/harness/checks.py) |
| **Citations** | Research answers must cite fetched sources, and quotes must really be on the page. | [`parts/citations.py`](../src/harness/parts/citations.py) |
| **Reviewer** | A second agent with a fixed rubric sees only the task and the diff and can send the work back. When its rounds are used up the work passes without approval, and the trace records it. | [`parts/reviewer.py`](../src/harness/parts/reviewer.py) |
| **Memory** | A feature list only the harness can mark as passed, progress notes, one commit per feature, resumable jobs. See [Jobs](#jobs). | [`job.py`](../src/harness/job.py), [`repo.py`](../src/harness/repo.py) |
| **Context reset** | Before the context window overflows, the agent writes a handoff note and a fresh session continues. | [`parts/context_reset.py`](../src/harness/parts/context_reset.py), [`job.py`](../src/harness/job.py) |
| **Traces** | Every event as JSON lines, secrets removed, viewable as one HTML page. `harness run` keeps them, and its settings, outside the workspace. | [`trace.py`](../src/harness/trace.py) |
| **Evals** | A practice project with 8 coding and 4 research tasks, hidden graders, and a runner that compares harness configurations. | [`evals.py`](../src/harness/evals.py), [`dispatch.py`](../src/harness/dispatch.py), [`grading.py`](../src/harness/grading.py), [`practice/`](../practice) |
| **Lessons** | Classifies failures across traces and proposes `AGENTS.md` rules for repeated ones; a human accepts them. | [`lessons.py`](../src/harness/lessons.py) |

## Jobs

A job is a LangGraph graph in [`job.py`](../src/harness/job.py). The order of its steps is code; a model only works
inside `work`.

```mermaid
flowchart LR
    pick -- open feature --> work
    pick -- none --> E((end))
    work -- done --> finish --> pick
    work -- context full --> hand_off --> work
    work -- failed or crashed --> fail --> pick
    work -- rate limit or no model --> pause --> E
```

- **`work`** gives the feature to a fresh worker: a new session that sees the task, the notes and the recent commits.
- **`finish`** commits the work and then marks the feature passed.
- **`fail`** discards the changes, counts the attempt and notes why it failed for the next one. A feature gets
  `max_attempts` (2 by default) and is then left for a person, while the job goes on with the next one. One that used
  up `max_dollars` gets no second attempt, however it ended.
- **Discarding** puts the workspace back to its last commit. Files that the committed `.gitignore` or your own git
  settings ignore stay, so the next attempt finds, for example, the caches of the last one. So does what
  a `.gitignore` that is in no commit hides, like the one in a virtual environment, if it was there when the job
  started or at the last commit. New `.gitignore` files always go, also in an ignored folder. Add no files of your own
  while a job is open: they may be discarded.
- **What became of a feature** is written from the job's record in `.harness/features.json`, never from what the worker
  says.

**A stopped job** goes on with `harness run WORKSPACE --resume`, whether you pressed Ctrl-C or the harness was killed.
After each step LangGraph saves where the job is, in `.harness/checkpoint.sqlite`: the feature, the attempt, the
handoffs, the dollars spent, and how the last session ended, with its answer, but none of its messages.

- A session that was stopped runs again as the same attempt and finds its work so far in the workspace.
- Work that is finished is committed and marked as passed without another session, if every file the session changed is
  still as it left it, committed or not. Other files do not matter, but new ones go into the same commit. If you threw
  the work away or changed it, the feature gets a new session. The same happens when the session made a file that
  changes whenever the code runs, such as a `.coverage` that no `.gitignore` names. A job that stops with finished
  work stages it, as the commit would.
- The harness does not know how the finished work looked after a kill, with a full disk, if git could not add every
  file, or once git has cleaned up its record of it, by default not before two weeks. Then any change since the session
  started counts as the work, committed or not.
- `features.json` has the last word. If the checkpoint does not fit it, or is missing or damaged, the job goes on with
  the first open feature. The attempts so far still count, but the dollars spent on that feature start at $0.

These stop the job without counting an attempt, because no feature causes them; `--resume` continues:

- a rate limit, and a model that is not available: no server, or HTTP 401, 402, 403 or 404. With a 403 the provider
  may also have refused the content of the request; the job then stops again on every resume until you change the
  task. Other errors of the model count as a failed attempt;
- a sandbox that does not build;
- finished work that cannot be saved or committed, which then stays in the workspace. Once the cause is gone, resuming
  commits it;
- a failed attempt that cannot be discarded completely. Resuming tries again; if that fails too, put the workspace back
  to its last commit yourself.

An eval stops for the first two as well and keeps the runs it has finished.

## Running an eval

`harness eval` works through every task under every configuration, one run after the other. With `--workers N` a
dispatcher, a LangGraph graph with no model ([`dispatch.py`](../src/harness/dispatch.py)), hands them to N workers at
once:

- **Each run has its own** workspace, trace, containers and cookies. The runs share the model's client with its rate
  limit, and the sandbox image, which is built once.
- **The results keep the order of the runs,** whichever finishes first, and are saved after each one.
- **A run that crashes counts as failed** and stops no other. A rate limit, a model that is not available or a sandbox
  that does not build stops new runs; those at work go on to their end.
- **Ctrl-C ends the runs at work,** with their commands and containers, writes the results of the finished ones and
  ends the process without waiting for a model to answer. `kill` and a closed terminal do the same.

When to use it:

- **A hosted model** answers many requests at once, so N workers save time until `requests_per_minute` is used up.
- **A local model on one machine gains little.** The runs share its one GPU or CPU: a server that takes one request at
  a time makes the others wait, and one that takes several is slower on each. The wait counts toward `max_minutes`, so
  runs can fail that would pass alone. Each container may also use a CPU and 1 GB of memory (`[sandbox]`).
- **Do not compare the times** of runs that ran at once, with each other or with those of an eval with one worker: they
  include the wait for the others. The results table says how many ran at once. Compare pass rates, steps and tokens,
  and use one worker where time or the time limit matters.

## Choosing the parts

`parts` in the `[harness]` table of [`harness.toml`](../harness.toml) lists the middleware a session uses, by class
name. Leave a name out to switch that part off. The order of the list changes nothing: the code runs the parts in a
fixed order, because some orders are wrong. The other settings there tune a part (`checks`, `review_rounds`,
`max_steps`) or the job (`memory`, `max_attempts`, `max_resets`), and do nothing when their part is left out.
`checks` may not be empty: leave out `CheckGate` instead.

| Left out | What happens |
|---|---|
| `Guides` | The prompt has no map of the workspace and no guide to a research answer, and there is no `read_doc` tool. |
| `CheckGate`, `CitationGuard`, `Reviewer` | Nobody checks the code, the citations or the finished work. |
| `ContextReset` | A session goes on until a limit ends it, however full the context is. |
| `Budget` | A session has no limit on steps, time or dollars; one that never answers crashes at LangGraph's recursion limit (9,999 graph steps, over a thousand model calls). `max_dollars` without it is an error. |
| `LoopBreaker` | Nobody tells the model that it repeats a failing call. |
| `TrimHistory` | The model reads its own long replies back in full. |
| `ToolErrors` | An unexpected error in a tool ends the run with that error; an eval counts it as a failed run. Expected ones, such as a wrong path, still go back to the model. A sandbox that does not build ends the run either way. |
| `ToolRepair` | A tool call written as text counts as the final answer, and so does text beside a call with broken JSON; without such text, that call is an empty reply. `harness ping` does not repair calls then either. A call of an unknown tool still gets an error back. |

The evals measure what each part adds by leaving it out: a configuration in [`evals.toml`](../evals.toml) names what
it drops, such as `drop = ["Reviewer"]`. An eval runs unattended, so a configuration without `Budget` is an error
unless its own `drop` names it.
