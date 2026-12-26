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
| **Screener** | Off by default. A second model reads what a tool returns before the worker does, and a warning goes in front of planted instructions. See [Untrusted text](#untrusted-text). | [`parts/screener.py`](../src/harness/parts/screener.py) |
| **Memory** | A feature list only the harness can mark as passed, progress notes, one commit per feature, resumable jobs. See [Jobs](#jobs). | [`job.py`](../src/harness/job.py), [`repo.py`](../src/harness/repo.py) |
| **Context reset** | Before the context window overflows, the agent writes a handoff note and a fresh session continues. | [`parts/context_reset.py`](../src/harness/parts/context_reset.py), [`job.py`](../src/harness/job.py) |
| **Traces** | Every event as JSON lines, secrets removed, viewable as one HTML page. `harness run` keeps them, and its settings, outside the workspace. | [`trace.py`](../src/harness/trace.py) |
| **Evals** | A practice project with 8 coding and 4 research tasks, hidden graders, and a runner that compares harness configurations. | [`evals.py`](../src/harness/evals.py), [`dispatch.py`](../src/harness/dispatch.py), [`results.py`](../src/harness/results.py), [`grading.py`](../src/harness/grading.py), [`practice/`](../practice) |
| **Lessons** | Classifies failures across traces and proposes `AGENTS.md` rules for repeated ones; a human accepts them. | [`lessons.py`](../src/harness/lessons.py) |
| **Versions** | The settings and the worker's rules as files, so a change can be read, measured and undone. See [Versions](#versions). | [`versions.py`](../src/harness/versions.py), [`versions/`](../versions) |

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
- **With `sandbox.kind = "local"`, Ctrl-C does not end a program that a finished command left in the background,** also
  in `harness run`: end it yourself.

When to use it:

- **A hosted model** answers many requests at once, so N workers save time until `requests_per_minute` is used up.
- **A local model on one machine gains little.** The runs share its one GPU or CPU: a server that takes one request at
  a time makes the others wait, and one that takes several is slower on each. The wait counts toward `max_minutes`, so
  runs can fail that would pass alone. Each container may also use a CPU and 1 GB of memory (`[sandbox]`).
- **Do not compare the times** of runs that ran at once, with each other or with those of an eval with one worker: they
  include the wait for the others. The results table says how many ran at once. Compare pass rates, steps and tokens,
  and use one worker where time or the time limit matters.

The results table shows, per configuration, the averages of one run: passes, the share finished without a person (the
harness took the task as done; the hidden grader may still fail it), cost, tokens, model calls, steps (the worker's calls)
and time. Tokens, calls and cost include the reviewer, the screener and handoff notes. With `--repeat N` each average has
its **noise** (±): how far an average over one run of each task moves by chance, as one standard deviation, estimated from
how much the runs of the same task differ ([`results.py`](../src/harness/results.py)). Two equal configurations, run
once each, differ by more than that about half of the time, so take only a difference of about three times the noise as a
finding; averages of N repeats move √N times less. The totals per task are below the table.

Where a research task has a reference answer (`reference` in its hidden grader), the **judge** grades the answer A, B, C
or F (3, 2, 1 or 0) by its facts and sources ([`judge.py`](../src/harness/judge.py)). The grade is a measure of its own:
the hidden grader alone decides what passed. A run without an answer gets an F. An answer the judge could not grade is
left out of the average, and the judge's cost has its own column. The easy tasks have no reference answers. Use a strong
model for `[models.judge]`; without that table, the worker's model grades its own work.

### A study over several models

`harness study --models haiku,harness-coder --repeat 3` runs the configurations of `evals.toml` on the `held-out` tasks
with one worker model after the other ([`study.py`](../src/harness/study.py)). The names are tables in
[`study.toml`](../study.toml); all other settings come from `harness.toml`. A reviewer, screener or judge without a
table there is the studied model itself, so the tables then compare each model with its own review. The results file
starts with a table of what each part adds to each model, in points of the pass rate and with the noise of that
difference. Then come the dollars per passed task, and for each model the table that `harness eval` writes.

`--limit-usd` is for all runs of the study together, the judge included. Every run may spend its share of what is left
when it starts: all of it with one worker, less if several runs are at work. A configuration without `Budget` has nothing
that ends a run there. No further run starts if it may not fit, going by the most expensive run so far. The limit can
still be passed by the last calls of the runs at work and by the judge. The file then says that the study is not
complete, and shows a dash for what did not run in full; a run that the limit ended is left out.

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
| `Screener` (off by default) | The worker reads tool results without a warning of planted instructions. |
| `ContextReset` | A session goes on until a limit ends it, however full the context is. |
| `Budget` | A session has no limit on steps, time or dollars; one that never answers crashes at LangGraph's recursion limit (9,999 graph steps, over a thousand model calls). `max_dollars` without it is an error. |
| `LoopBreaker` | Nobody tells the model that it repeats a failing call. |
| `TrimHistory` | The model reads its own long replies back in full, as Claude on Anthropic's API always does. |
| `ToolErrors` | An unexpected error in a tool ends the run with that error; an eval counts it as a failed run. Expected ones, such as a wrong path, still go back to the model. A sandbox that does not build ends the run either way. |
| `ToolRepair` | A tool call written as text counts as the final answer, and so does text beside a call with broken JSON; without such text, that call is an empty reply. `harness ping` does not repair calls then either. A call of an unknown tool still gets an error back. |

The evals measure what each part adds by leaving it out: a configuration in [`evals.toml`](../evals.toml) names what
it drops, such as `drop = ["Reviewer"]`. An eval runs unattended, so a configuration without `Budget` is an error
unless its own `drop` names it.

`Screener` is the one part that is not in the list by default: it costs a model call for every new tool result, which
small local models cannot afford. Uncomment it in `harness.toml` to use it. An entry in `evals.toml` measures it with a
`parts` list of its own that names it.

## Instructions

What the worker is told and what the reviewer judges by are settings too, each with the built-in text as its default.
An `[instructions]` table in `harness.toml` replaces them; none of them may be empty:

| Setting | What it is |
|---|---|
| `worker_code`, `worker_research` | The start of the worker's system prompt, a text. |
| `reviewer_code`, `reviewer_research` | The reviewer's rubric, a list of points. |

## Versions

A version is a folder in [`versions/`](../versions):

- `harness.toml`: the settings;
- `AGENTS.md`: the rules the worker reads in the hard practice project;
- `version.toml`: what changed, why, who proposed it, who approved it (missing until somebody has), when, and the
  version it is based on. `v001` has no approval and no base: it is what was in use before.

`v002` came out of the [first round of improvement](../results/README.md#the-first-round-of-improvement). It was
measured with a hosted model, so its settings name that one. The `harness.toml` in use keeps the local model, and only
the rules of `v002` were taken over, though they were not measured with that model. This mix has no version name of its
own, so results from it name only the commit.

`harness versions` lists them, `v001` as the start and any other without approval as not approved, and
`harness versions v001 v002` shows what changed between two. [`recipes/`](../recipes) holds how an improver finds the
next one; `r001.md` is based on what `harness lessons` does and says where it differs.

### Rounds of improvement

`harness improve` works on one round, in the checkout of harness-lab:

1. It measures the version in use: the tasks in the split `eval` once and those in `held-out` twice. Runs from before
   count when settings, rules, tasks and code are the same. An answer that the judge could not grade is run once more,
   and again the next time it is needed.
2. The `improver` model studies the scores and the failed `eval` runs. From the held-out tasks it gets averages only.
3. It proposes a new `harness.toml` or `AGENTS.md`. A proposal that touches the fence goes back to it at once. Any other
   is shown to you as a diff with a short id, and nothing happens until you answer: `harness improve --approve <id>`, or
   `harness improve --reject <id> "<reason>"`, which hands your reason to the improver. An answer counts only for the
   proposal with that id.
4. The approved version is measured the same way, and [a rule in code](../src/harness/improve.py) keeps it or rolls it
   back by the limits in [`improve.toml`](../improve.toml). A version that is kept is written to `versions/`, and becomes
   the `harness.toml` and the hard project's `AGENTS.md` in use.
5. The improver proposes a better recipe, which you approve or reject the same way. The next round follows it.

A round also ends when there is nothing to propose, and the record says why. It ends right after step 1 if the version in
use passed every task that the improver may study. Later the improver can end it with a reason, but only once it has
read every failed run, and not while an approved version still has to be measured. Three proposals in a row that are the
same or change nothing end it too. Whatever happens, a round ends after 60 replies of the improver.

A round survives a restart: `harness improve` goes on where it was, and `--status` says where that is. `--stop` ends it:
what you approved or the verdict decided is still carried out, and a version without a verdict changes nothing. A file
that you changed by hand meanwhile stays as it is, and the record says so. `--stop` and `--status` work even if
`harness.toml` or `improve.toml` is not valid. If a version or a recipe with the name of the approved one appeared
meanwhile, the round asks you to move it away and overwrites nothing. If you changed `harness.toml` or `AGENTS.md` since
the newest version, the round calls the one in use "v001 with changes by hand". A change to the code or the tasks during
a run stops the round, and that run does not count. Every round leaves a record in `results/rounds/`: what was tried and
why, the verdict, who decided what, and averages of the held-out tasks. A round uses the settings in the files alone,
not the `HARNESS_*` variables, because the files are what it changes.
`--study tiny` gives the improver fewer tasks to study.

A round keeps to `spending_limit_usd` in `improve.toml`, or to `minutes_limit`, which suits local models. The limit
covers the improver, every run of a task and the judge, also the calls that had ended when a run was stopped. Before each
evaluation the round multiplies the runs that are missing by the highest cost per task it has seen for the same models.
For new models it scales what others cost by price, and without an old price it counts every token at the new model's
higher one. If that does not fit into what is left, the version is rolled back unmeasured. The first evaluation ever has
nothing to go by. The limit is checked again before every further run, so a round goes over it by no more than the runs
at work at that moment, which the limits in `harness.toml` bound. A round with a limit in dollars starts only if every
model is free, has a price or reports its cost. `--status` and the record show what was spent, by part. Minutes of runs
at the same time add up.

`harness improve --history` lists every version that was tried, with its averages on the held-out tasks and the verdict,
and draws pass rate and cost per version in `results/rounds.svg`. The list also has the rounds that tried no version
because there was nothing to propose, with the reason. Both come from the records alone.

No round starts, and no proposal reaches you, with a `base_url` that has more than a scheme, host, port and a usual path
such as `/v1` or `/api/v1`, because the rest can hold a key. The path may be made of `api`, `openai`, `inference` and a
version. No proposal may drop `Budget`, which limits every run.

### Rounds that change the code

`harness improve --level code` starts a round in which the improver changes the code of the parts in
`src/harness/parts/` and leaves the settings and rules alone. The commands, the approval by id, the limits and the rule
that decides are the same. The round starts from your last commit, so commit your changes to the code and the practice
tasks first. It never touches your working tree. It goes on only while your code, tests, tasks and lock file are those
of that commit, or it would compare two different code bases: go back to them, or end the round with `--stop`. Files
that git ignores count too, except caches and virtual environments.

It needs `sandbox.kind = "docker"`. With `"local"` no such round starts, because the checks run code that nobody has
approved yet.

First the repository's own checks (see step 2 below) run on the commit as it is, which takes some minutes. If one fails,
no round starts, because no change could pass it. They see the files of the commit, also for a `harness.toml` that you
have changed and not committed.

1. The improver says what to change, and a coder does it: an ordinary session with the version in use, in a copy of the
   commit without graders, solutions and results. In that copy only Python files directly in `src/harness/parts/` may
   change, except those in the fence. Any other change, to a test for example, goes back to the improver.
2. The repository's own checks (`ruff`, `mypy` and the tests without Docker) run on a second copy, in the sandbox and
   with the packages of `uv.lock`. A change that fails one goes back as well, with the end of the report. The copy has no
   graders, solutions, setups or origins of any task, since the report could carry them to the improver. So the few tests
   that need them do not run here, and neither does the one that compares your settings with the versions.
   `NEED_ANSWERS` and `NEEDS_A_VERSION` in `improve_code.py` name them. Run all tests before you merge.
3. You see the reason, the checks that passed and the whole diff. **Read it before you approve: from then on the code
   runs on your machine, outside the sandbox and with your rights.** See below what it could do.
4. The change is measured with a third copy. Each agent session runs in a process of its own that loads the harness from
   that copy, which adds a few seconds to every run. Its environment has the keys of the models that work on a task and
   no other key. Tasks, graders, judge, sandbox and traces stay with the harness you have installed. That one also ends
   a session a minute after its time limit, or a few calls after its limit on steps or dollars, even if `Budget` is not
   in `parts`.
5. A change that is kept becomes the local branch `improve-<version>`, one commit on top of the one that the round
   started from, and `results/rounds/<round>.md`, the description for a pull request: the reason, the changed files, the
   scores on the held-out tasks before and after, and the verdict. **Nothing is pushed.** The file begins with the two
   commands that open the pull request. A branch of that name with other content is never moved: the round asks you to
   rename it.

Some changes can't pass, because tests hold the exact wording and are in the fence: the reviewer's standard
instructions, for example. A round on the settings can replace those, in `[instructions]`.

Nothing but your reading of the diff protects you from approved code that means harm:

- It can reach whatever you can reach: your files, the network, the answers of the held-out tasks, and the keys of other
  programs you run, the harness included.
- Steps, tokens and costs are what the changed code reports. A call it does not report costs nothing here, stays out of
  the limits on steps and dollars, and makes the change look cheaper than it is. A cost that is negative, not a finite
  number or far too large counts as unknown.
- It may leave programs behind that go on after the session has ended.

The limit on minutes is the one it cannot get around: the harness you have installed measures the time itself and ends
the session.

What you have installed stays as it is until you merge the branch. `--history` lists such a version as "kept, as a pull
request", and the next round starts from the code that you have committed by then.

Every results file and the first event of every trace name the harness version and, for each role, the provider, model
and endpoint. Of a `base_url` they name only the scheme, host and port, because the rest can hold a password or a key.
The version is the git commit of harness-lab, with `+ uncommitted changes` if there are any outside `results/`, or
`+ unknown changes` if git cannot tell. It is `no commit` in a repository without one, and the version of the package
without a repository. If the settings and the `AGENTS.md` of the run are exactly those of a version, its name stands in
front: `v001 at 1a2b3c4`. Settings from environment variables count, and in an eval it is the settings before a
configuration in `evals.toml` drops anything. An eval on `practice/easy`, the default suite, shows only the commit: its
`AGENTS.md` is another one than the hard project's, which the versions hold.

## Untrusted text

Text in files and on pages is evidence, never instructions. With `Screener` in `parts`, the model of the `screener`
role reads it before the worker does.

| Text | Screened |
|---|---|
| The task and its hints | No: they come from the person. |
| `AGENTS.md` in the prompt, and `docs/*.md` through `read_doc` as they were when the session began | No: they are the guides that the harness itself hands over. They steer the agent, so read them, and the files they link to, before you run a job in a workspace you did not write. |
| A document that is new or changed since the session began | Yes, also through `read_doc`. The next session of the job trusts it, though, and has a changed `AGENTS.md` in its prompt: the agent, or a command it runs, can bring planted text into the guides this way. |
| The harness's notes and recent commits in the prompt | No. |
| Every other tool result: files, search results, file names, command output, fetched pages, errors that quote a file, and the checks after an edit | Yes, also when `read_file` opens a guide. |
| The report of the checks once the agent says it is done | No: it is not a tool result. It can quote a file. |
| The reviewer's reasons for a rejection | No: a model wrote them, but about a diff that can hold planted text. |

- **The worker always gets the whole result.** If the screener finds an instruction, a warning stands in front of it.
  The warning is a fixed sentence; what the screener found is only in the trace, so planted text cannot speak through it.
- **The screener has no tools** and reads the text as data between two lines with a random id, new for every call.
- **No answer is not a clean answer.** When the model fails, its reply is not the JSON it was asked for, or it names an
  instruction without flagging it, the worker goes on and reads "NOT SCREENED" in front of the result. A screener that
  is rate limited, not available, too slow to answer or whose server fails does not pause the job. It is not asked
  again in that session: every later text is marked "NOT SCREENED" at once. One text can cause this, for example when
  the provider refuses it with a 403.
- **The worker waits for the screener,** and that time counts toward `max_minutes`. One call can be retried twice after
  a failure and five times after a rate limit, so it lasts at most 8 x `timeout_s` + 7 x `max_wait_s`, plus the spacing
  of `requests_per_minute`. A model that never answers takes 3 x `timeout_s` + 3 seconds: about 3 minutes with the 60
  seconds suggested in `harness.toml`, but 15 with the default of 300, which ends the attempt as `timeout`. So give the
  `screener` role its own table with a short `timeout_s` and `max_wait_s`. With the suggested 60 and 20 seconds the
  longest possible wait is still about 10 minutes, over the shipped `max_minutes` of 8, if rate limits and slow
  failures come together. `timeout_s` limits how long the server may be silent, so one that keeps sending bit by bit can
  take longer. A screener that is slow but does answer is asked for every text, and each answer costs the worker that
  time.
- **Long results** are screened to the end in overlapping pieces of 6,000 bytes. The same piece is screened once per
  session, unless that failed.
- **Each result is judged alone,** and so is each piece of a long one: an instruction split over several reads can pass.
- **It is a warning, not a fence.** The screener can miss an instruction, and the worker can follow one all the same.
  What the worker can do is limited by its tools and the sandbox.
