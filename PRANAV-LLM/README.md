# PRANAV LLM — tokenizer / Transformer integration patch

This patch connects the custom `ByteBPE` tokenizer to the existing Transformer.
It does **not** replace or rewrite `model/layers.py` or `model/pranav_llm.py`.

## Install the patch

Copy the `model/tokenizer_bridge.py` file into your project's `model/` folder.
Copy `examples/chat_with_pranav.py` into your project's `examples/` folder.

Your project should contain:
- `tokenizer/tokenizer.py`
- `tokenizer/pranav_tokenizer.json` (created by training)
- `config/model_config.py`
- `model/layers.py`
- `model/pranav_llm.py`
- `model/tokenizer_bridge.py`
- `examples/chat_with_pranav.py`

## Run from VS Code terminal

Make sure `(ai)` is active, then:

```powershell
cd D:\PRANAV-LLM
python -m tokenizer.train_tokenizer --input data --vocab-size 8000
python examples/chat_with_pranav.py
```

The bridge changes only `config.vocab_size` to the tokenizer's actual vocabulary size
before creating a new model. The Transformer blocks, attention, RoPE, RMSNorm,
SwiGLU, and next-token forward pass remain the same.

## Important training note

The sample corpus is tiny, so generated text from a randomly initialized model will
not be meaningful yet. This integration test verifies that token IDs can enter your
Transformer and that the model can produce token IDs which decode back to text.
Real language ability requires a substantially larger, clean, licensed corpus and
training the model from scratch.

Do not load a checkpoint created with a different vocabulary size. If the tokenizer
changes, create a new model or use a deliberately designed embedding-resize migration.
