import argparse
import json
import os
import re
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
TOKENIZER_PATH = ROOT / "tokenizer" / "pranav_tokenizer.json"
OUTPUT_DIR = ROOT / "data" / "sft"

API_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
DEFAULT_MODEL = "gemini-flash-lite-latest"
MAX_CONTEXT = 220


def load_tokenizer():
    import sys
    sys.path.insert(0, str(ROOT))
    from tokenizer.tokenizer import ByteBPE
    return ByteBPE.load(str(TOKENIZER_PATH))


def extract_text(data):
    parts = []

    for step in data.get("steps", []):
        if step.get("type") == "model_output":
            for item in step.get("content", []):
                if item.get("type") == "text":
                    parts.append(item.get("text", ""))

    return "\n".join(parts).strip()


def parse_json_response(text):
    text = re.sub(r"^\s*```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```\s*$", "", text)

    start = text.find("{")
    end = text.rfind("}")

    if start < 0 or end <= start:
        raise ValueError("Teacher did not return a JSON object.")

    data = json.loads(text[start:end + 1])

    if not isinstance(data, dict):
        raise ValueError("JSON root must be an object.")

    examples = data.get("examples")

    if not isinstance(examples, list):
        raise ValueError("JSON must contain an examples array.")

    return examples


def is_correct_language(text, language):
    letters = [c for c in text if c.isalpha()]

    if not letters:
        return False

    tamil_letters = sum(
        0x0B80 <= ord(c) <= 0x0BFF for c in letters
    )

    if language == "ta":
        return tamil_letters / len(letters) >= 0.20

    return tamil_letters / len(letters) <= 0.05


def validate_example(example, language, tokenizer):
    if not isinstance(example, dict):
        return None

    if example.get("language") != language:
        return None

    user = example.get("user")
    assistant = example.get("assistant")

    if not isinstance(user, str) or not isinstance(assistant, str):
        return None

    user = user.strip()
    assistant = assistant.strip()

    if len(user) < 3 or len(assistant) < 10:
        return None

    if len(user) > 1500 or len(assistant) > 3000:
        return None

    if not is_correct_language(user, language):
        return None

    if not is_correct_language(assistant, language):
        return None

    sequence = (
        f"User: {user}\nAssistant: {assistant}"
    )

    token_ids = tokenizer.encode(
        sequence,
        add_bos=True,
        add_eos=True
    )

    if len(token_ids) > MAX_CONTEXT:
        return None

    return {
        "language": language,
        "user": user,
        "assistant": assistant
    }


def normalize_question(text):
    import re
    text = text.casefold().strip()
    text = re.sub(r"[^\w\s]", "", text, flags=re.UNICODE)
    return " ".join(text.split())


def load_existing(path, language, tokenizer):
    records = []
    seen = set()

    if not path.exists():
        return records, seen

    with path.open("r", encoding="utf-8") as file:
        for line in file:
            try:
                raw = json.loads(line)
                item = validate_example(raw, language, tokenizer)

                if item is None:
                    continue

                key = normalize_question(item["user"])

                if key not in seen:
                    records.append(item)
                    seen.add(key)

            except (ValueError, KeyError, TypeError):
                continue

    return records, seen


def teacher_request(api_key, model, language, count):
    language_name = {
        "en": "English",
        "ta": "Tamil"
    }[language]

    prompt = f"""
Create exactly {count} high-quality assistant training examples
written entirely in natural {language_name}.

Topics should cover:
- General assistant conversation
- Computer science and programming
- Mathematics and science
- Logical reasoning
- Helpful explanations
- Responsible assistant behavior

Requirements:
- Questions and answers must both use {language_name}.
- Answers must be accurate, clear and self-contained.
- Every question must be distinct in meaning and wording.
- Do not repeat common templates, greetings, examples or topics.
- Generate a broad variety of topics; do not concentrate on a few subjects.
- Avoid repetitive questions and generic answers.
- Do not reuse any question from earlier batches.
- Do not invent personal facts or claim real-world actions.
- Keep each example very concise: questions should be 5-15 words and answers 20-45 words. Keep the complete conversation comfortably below 220 tokens in the tokenizer.
  including User and Assistant labels.
- Do not translate English examples into Tamil mechanically.
- Do not include markdown or explanations outside the JSON.

Return only this JSON structure:
{{
  "examples": [
    {{
      "language": "{language}",
      "user": "question",
      "assistant": "answer"
    }}
  ]
}}
"""

    response = requests.post(
        API_URL,
        headers={
            "x-goog-api-key": api_key,
            "Content-Type": "application/json"
        },
        json={
            "model": model,
            "input": prompt
        },
        timeout=120
    )

    response.raise_for_status()

    data = response.json()

    if data.get("status") != "completed":
        raise RuntimeError(
            f"Teacher interaction status: {data.get('status')}"
        )

    text = extract_text(data)

    if not text:
        raise RuntimeError("Teacher returned no text output.")

    return parse_json_response(text)


def generate_language(language, target, batch_size, model, tokenizer, split="train"):
    api_key = os.environ.get("GOOGLE_API_KEY")

    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY is not configured.")

    output_dir = OUTPUT_DIR / language
    output_dir.mkdir(parents=True, exist_ok=True)

    output_path = output_dir / f"{split}.jsonl"

    records, seen = load_existing(output_path, language, tokenizer)

    other_split = "validation" if split == "train" else "train"
    other_path = output_dir / f"{other_split}.jsonl"
    _, other_seen = load_existing(other_path, language, tokenizer)

    cross_split_duplicates = len(seen & other_seen)
    seen.update(other_seen)

    print(f"\nLanguage: {language}")
    print(f"Existing cross-split question conflicts: {cross_split_duplicates}")
    print(f"Existing valid examples: {len(records)}")
    print(f"Target total: {target}")

    requests_without_progress = 0

    while len(records) < target:
        requested = min(batch_size, target - len(records))

        batch = None

        for retry in range(3):
            try:
                batch = teacher_request(
                    api_key,
                    model,
                    language,
                    requested
                )
                break
            except Exception as error:
                print(
                    f"Request failed ({retry + 1}/3): "
                    f"{type(error).__name__}: {error}"
                )

                if retry < 2:
                    time.sleep(3 * (retry + 1))

        if batch is None:
            raise RuntimeError(
                f"Could not generate the next {language} batch."
            )

        added = 0

        with output_path.open("a", encoding="utf-8") as file:
            for raw in batch:
                item = validate_example(
                    raw,
                    language,
                    tokenizer
                )

                if item is None:
                    continue

                key = normalize_question(item["user"])

                if key in seen:
                    continue

                file.write(
                    json.dumps(item, ensure_ascii=False) + "\n"
                )
                file.flush()

                seen.add(key)
                records.append(item)
                added += 1

                if len(records) >= target:
                    break

        print(
            f"Accepted: {added} | "
            f"Total: {len(records)}/{target}"
        )

        if added == 0:
            requests_without_progress += 1
        else:
            requests_without_progress = 0

        if requests_without_progress >= 5:
            raise RuntimeError(
                "Five consecutive batches produced no new valid examples."
            )

    print(f"Saved: {output_path}")
    return len(records)


def main():
    parser = argparse.ArgumentParser(
        description="Generate bilingual PRANAV SFT teacher data."
    )

    parser.add_argument("--per-language", type=int, default=10)
    parser.add_argument("--batch-size", type=int, default=5)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument(
        "--language",
        choices=["en", "ta", "both"],
        default="both"
    )

    parser.add_argument("--split", choices=["train", "validation"], default="train")

    args = parser.parse_args()

    if args.per_language < 1 or args.batch_size < 1:
        raise ValueError("Example counts must be positive.")

    tokenizer = load_tokenizer()

    print("PRANAV tokenizer loaded:", tokenizer.vocab_size)
    print("Teacher model:", args.model)

    languages = (
        ["en", "ta"]
        if args.language == "both"
        else [args.language]
    )

    for language in languages:
        generate_language(
            language,
            args.per_language,
            args.batch_size,
            args.model,
            tokenizer,
            args.split
        )

    print("\nTeacher generation completed.")


if __name__ == "__main__":
    main()




