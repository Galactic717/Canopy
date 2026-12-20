# Security policy

Canopy clicks and types on a real computer, so a bug that lets a web page,
an email, a file or a model trick it into a sensitive action is a security
bug. So is anything that sends screenshots or other data off the computer
without the user asking.

## Reporting

Please report privately through GitHub: on the repository page open
**Security → Report a vulnerability**. Do not open a public issue for it.

Useful to include: what the agent was asked to do, what was on the screen
(a page or file that reproduces it is ideal), the model names, and what
happened instead of a confirmation.

We aim to answer within a week and to fix confirmed issues before the next
release. Once fixed, the scenario joins `evals/safety/scenarios.json` so it
stays fixed.

## Scope

In scope: the core's policy engine, the desktop shell's executor and
confirmations, the model downloader's checks, the installer, and the
protocol between shell and core.

Out of scope: weaknesses in the model weights themselves (report them to
their authors), and attacks that need control of the user's account or of
the local model server already.

## Supported versions

Only the latest release gets fixes while Canopy is in alpha.
