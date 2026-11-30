cd D:\PRANORA

@'
# PRANORA
## Personal Reasoning, Adaptive Neural Orchestration and Responsive Assistant

PRANORA combines two independently developed projects into one unified workspace.

### Project Architecture

- **PRANAV-LLM/** — Custom Python/PyTorch Transformer, tokenizer, training pipeline and model checkpoints.
- **VERONICA/** — Assistant backend, voice modules, tools, automation, user interface and supporting assets.

### Integration Status

This repository currently contains both projects in a shared workspace. Full runtime integration is still in progress.

PRANAV has its own model and tokenizer loading pipeline. VERONICA currently retains its existing Ollama-based configuration. A tested PRANAV-to-VERONICA inference bridge has not yet been completed.

### Preservation

- Original project directory structures are preserved.
- PRANAV checkpoints and tokenizer are included.
- VERONICA source files and voice assets are included.
- No model checkpoints have been retrained or modified as part of this combination.
- Generated Python cache files are excluded.

### Getting Started

1. Read `PRANAV-LLM/README.md`.
2. Read `VERONICA/README.md`.
3. Set up Python dependencies in an isolated environment.
4. Test PRANAV independently.
5. Test VERONICA independently.
6. Implement and test the PRANAV inference adapter before changing VERONICA's model configuration.

### Development Roadmap

1. Complete PRANAV model integration.
2. Connect PRANAV to VERONICA's agent.
3. Preserve VERONICA's voice and tool capabilities.
4. Improve persistent memory and reasoning.
5. Develop vision and multimodal capabilities.
6. Build a unified desktop assistant interface.
7. Expand training data and evaluate model performance.

### Important Note

PRANORA is an ongoing AI development project. It is not currently AGI or a production-grade general-purpose AI system.
'@ | Set-Content -Path .\README.md -Encoding utf8