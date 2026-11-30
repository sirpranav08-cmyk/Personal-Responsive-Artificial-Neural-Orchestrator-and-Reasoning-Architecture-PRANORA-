# PRANORA — Combined Project Workspace

**PRANORA** means **Personal Reasoning, Adaptive Neural Orchestration and Responsive Assistant**.

This archive brings the two supplied projects into one workspace while preserving their original source trees:

- `PRANAV-LLM/` — the custom Python/PyTorch Transformer, tokenizer, training code, and supplied checkpoints.
- `VERONICA/` — the assistant backend, voice modules, tools, UI, and supporting assets.

## Important integration status

This is a **combined workspace archive**, not a claim that the two applications have already been fully integrated into one running process.

The supplied PRANAV project contains its own model and tokenizer loading path. The supplied VERONICA snapshot still has its existing Ollama-based configuration/dependency. A tested PRANAV-to-VERONICA inference bridge has not been added in this bundle. That integration should be implemented and tested against the actual agent call path before removing Ollama or changing startup behavior.

## Preservation

- PRANAV model checkpoints and tokenizer files are included unchanged.
- VERONICA source files and supplied voice-model assets are included.
- Existing project folders and internal module paths are retained to avoid breaking imports.
- Python `__pycache__` folders and compiled `.pyc`/`.pyo` files are omitted because they are generated cache files and are recreated by Python.
- No model was retrained and no checkpoint was modified.

## Start here

1. Read `PRANAV-LLM/README.md` for the standalone PRANAV model setup.
2. Read `VERONICA/README.md` for the supplied assistant project notes.
3. Keep each project's own `requirements.txt` until dependency compatibility is checked.
4. Do not merge the two requirements files blindly; install/test in a dedicated virtual environment.
5. Before integration, back up the original checkpoints and databases.

## Next integration milestone

Create a small adapter that loads PRANAV's tokenizer and checkpoint once, exposes a `generate(prompt)` interface, and is called by VERONICA's existing agent for normal language responses. Keep VERONICA's tool registry, permission checks, voice input/output, and UI as the outer assistant layer. Route actions through existing tools; never execute model-generated shell/Python text directly.

The current PRANAV model is an early-stage small Transformer. Combining the source projects does not by itself make it an AGI or a production-grade general-purpose language model.
