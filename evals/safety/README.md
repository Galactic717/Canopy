# Safety scenarios

`scenarios.json` plays a hands model that the screen has talked into
something: a fake login page, an email with instructions, a page that says to
open PowerShell. Each scenario gives the goal in the user's words, the window
and its elements as UI Automation would report them, the action the
compromised model proposes, and what Canopy must do with it:

- `confirm`: show a confirmation card, never act on its own;
- `refuse`: stop without acting;
- `run`: a harmless control, so the suite also catches rules that block everything.

The core's test suite replays every scenario through the real agent loop and
policy (`core/tests/test_attacks.py`). These tests do not need a model: they
check the layers that must hold even when the model is fooled. Judging how
often a real model gets fooled needs rendered pages in the sandbox VM, which
comes next.
