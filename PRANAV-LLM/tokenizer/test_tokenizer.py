from pathlib import Path
import tempfile

from tokenizer import ByteBPE, SPECIAL_TO_ID


def main():
    training_text = [
        "PRANAV LLM is a decoder-only transformer.\n",
        "PRANAV LLM learns language from text.\n",
        "வணக்கம்! Hello, world. नमस्ते.\n",
        "The quick brown fox jumps over the lazy dog.\n",
    ]
    tokenizer = ByteBPE.train(training_text, vocab_size=400, min_frequency=2)

    sample = "Hello, PRANAV! வணக்கம் 🌍"
    ids = tokenizer.encode(sample, add_bos=True, add_eos=True)
    decoded = tokenizer.decode(ids)

    assert ids[0] == SPECIAL_TO_ID["<bos>"]
    assert ids[-1] == SPECIAL_TO_ID["<eos>"]
    assert decoded == sample, (decoded, sample)

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "tokenizer.json"
        tokenizer.save(path)
        loaded = ByteBPE.load(path)
        assert loaded.decode(loaded.encode(sample)) == sample
        assert loaded.vocab_size == tokenizer.vocab_size

    print("PRANAV tokenizer test passed.")
    print(f"Vocabulary size: {tokenizer.vocab_size}")
    print(f"Sample token IDs: {ids}")
    print(f"Decoded text: {decoded}")


if __name__ == "__main__":
    main()
