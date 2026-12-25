# The harness

How harness-lab v1 works: what each part does and where its code is. In v2 each part becomes a LangChain middleware
in [`parts/`](../src/harness/parts) (see [V2_SPEC.md](V2_SPEC.md)).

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
    R -- approve --> J["Job<br/>mark passed · commit · progress note"]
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
| **Memory** | A feature list only the harness can mark as passed, progress notes, one commit per feature, resumable jobs. | [`job.py`](../src/harness/job.py), [`repo.py`](../src/harness/repo.py) |
| **Context reset** | Before the context window overflows, the agent writes a handoff note and a fresh session continues. | [`parts/context_reset.py`](../src/harness/parts/context_reset.py), [`job.py`](../src/harness/job.py) |
| **Traces** | Every event as JSON lines, secrets removed, viewable as one HTML page. `harness run` keeps them, and its settings, outside the workspace. | [`trace.py`](../src/harness/trace.py) |
| **Evals** | A practice project with 8 coding and 4 research tasks, hidden graders, and a runner that compares harness configurations. | [`evals.py`](../src/harness/evals.py), [`grading.py`](../src/harness/grading.py), [`practice/`](../practice) |
| **Lessons** | Classifies failures across traces and proposes `AGENTS.md` rules for repeated ones; a human accepts them. | [`lessons.py`](../src/harness/lessons.py) |

Every part can be switched off in [`harness.toml`](../harness.toml). That is how the evals measure what each one adds.
