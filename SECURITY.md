# Security policy

## Reporting a vulnerability

Report it privately: open the repository's **Security** tab and choose **Report a vulnerability**
([direct link](https://github.com/FarukValjevac/Harness-Lab/security/advisories/new)). Please do not open a public
issue for it.

Include what you found, the commit you used, the model and provider, and the steps, task or file that trigger it.
You will get a first answer within a week. Once a fix is merged, the advisory is published with credit to you,
unless you prefer otherwise.

## What counts

harness-lab lets a model run tools: file tools locked to a workspace, commands from an allowlist in a Docker
container without network, and web tools limited to public addresses. Anything that lets the model get past those
limits counts, for example:

- a command that escapes the container, reaches the network or runs a program that is not allowlisted;
- a file tool that reads or writes outside the workspace, or touches `.git` or `.harness`;
- a web tool that reaches a local or private address;
- a token or key that ends up in a trace or a results file;
- a crafted task, page or model answer that makes the harness run code on the host.

`sandbox.kind = "local"` runs commands on your machine without isolation by design; problems that need it are not
vulnerabilities. A model that fails a task, or a wrong eval result, is not a vulnerability either: use the
[bug report form](https://github.com/FarukValjevac/Harness-Lab/issues/new?template=bug.yml).

## Supported versions

Fixes go into `main`.
