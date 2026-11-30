
from pathlib import Path
import shutil

path = Path("tools/registry.py")
source = path.read_text(encoding="utf-8")

start_marker = "                # Remove common command prefixes."
end_marker = "                if data.get(\"diagram_type\") != \"architecture\":"

start = source.find(start_marker)
end = source.find(end_marker, start)

if start < 0 or end < 0:
    raise SystemExit(
        "PATCH NOT APPLIED: title-processing section not found. "
        "Original file unchanged."
    )

section = source[start:end]
lines = section.splitlines(keepends=True)

# Move the entire title-processing section four spaces inward.
fixed_lines = []
for line in lines:
    if line.strip():
        fixed_lines.append("    " + line)
    else:
        fixed_lines.append(line)

updated = source[:start] + "".join(fixed_lines) + source[end:]

backup = Path("tools/registry.py.before_title_indent.bak")
shutil.copy2(path, backup)
path.write_text(updated, encoding="utf-8", newline="")

print("Title indentation repaired.")
print(f"Backup created: {backup}")
