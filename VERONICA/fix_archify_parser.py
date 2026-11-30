
from pathlib import Path
import re
import shutil

path = Path("tools/registry.py")
source = path.read_text(encoding="utf-8")

pattern = re.compile(
    r"(?m)^            def parse_json_output\(output: str\):.*?"
    r"(?=^            try:\s*$)",
    re.DOTALL,
)

replacement = '''            def parse_json_output(output: str):
                """Parse model JSON and repair common syntax errors."""
                import json
                from json_repair import repair_json

                start = output.find("{")
                if start < 0:
                    raise ValueError("No JSON object found in model output.")

                candidate = output[start:].strip()

                try:
                    result = json.loads(candidate)
                except json.JSONDecodeError:
                    result = repair_json(candidate, return_objects=True)

                if not isinstance(result, dict):
                    raise ValueError("The model response must be a JSON object.")

                return result

'''

updated, count = pattern.subn(lambda _: replacement, source, count=1)

if count != 1:
    raise SystemExit(
        "PATCH NOT APPLIED: parser block was not found. Original file unchanged."
    )

backup = Path("tools/registry.py.pre_parser_repair.bak")
shutil.copy2(path, backup)
path.write_text(updated, encoding="utf-8", newline="")

print("Parser repaired successfully.")
print(f"Backup created: {backup}")
