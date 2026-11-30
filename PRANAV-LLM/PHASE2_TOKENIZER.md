# PRANAV LLM — Phase 2: Custom BPE Tokenizer

This phase adds a byte-level Byte Pair Encoding (BPE) tokenizer implemented in pure Python.
It does not download or use a pretrained tokenizer or language model.

## 1. Activate your existing Anaconda environment

In the VS Code PowerShell terminal:

```powershell
conda activate ai
```

Your prompt should begin with `(ai)`.

## 2. Run the tokenizer test

From the project root (`D:\PRANAV-LLM`):

```powershell
python -m tokenizer.test_tokenizer
```

Expected:

```text
PRANAV tokenizer test passed.
```

## 3. Train your own tokenizer

A small starter corpus is included at `data/sample.txt`.

```powershell
python -m tokenizer.train_tokenizer --input data --vocab-size 8000 --output tokenizer/pranav_tokenizer.json
```

The trainer learns merges from your local `.txt` files. Add your own text files under `data/` (or pass other file/folder paths with `--input`) to build a more useful vocabulary.

The actual vocabulary may be smaller than the requested size if the corpus does not contain enough repeated pairs. This is normal.

## 4. Use the tokenizer

```python
from tokenizer import ByteBPE

tokenizer = ByteBPE.load("tokenizer/pranav_tokenizer.json")
token_ids = tokenizer.encode("Hello from PRANAV LLM", add_bos=True, add_eos=True)
text = tokenizer.decode(token_ids)
print(token_ids)
print(text)
```

## Special token IDs

| Token | ID |
|---|---:|
| `<pad>` | 0 |
| `<bos>` | 1 |
| `<eos>` | 2 |
| `<unk>` | 3 |

Byte IDs occupy 4–259. Learned BPE tokens start at 260.

## Important model integration note

The tokenizer's actual vocabulary size must match the model's `vocab_size` before training the model. After training the tokenizer, update `ModelConfig.vocab_size` to the printed **Actual vocabulary size**, then initialize a fresh model. Do not load weights created with a different vocabulary size.

This is a deliberately small, transparent educational BPE implementation. Its simple trainer repeatedly counts pairs and is intended for small/medium starter corpora, not multi-gigabyte datasets. Train on clean, licensed text and keep validation/test text separate from the training corpus.
