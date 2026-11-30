
from pathlib import Path
import re

path = Path(r"D:\jarvis-agent\agent\tools\registry.py")
source = path.read_text(encoding="utf-8")

# Match only the deterministic component-layout block.
pattern = re.compile(
    r'(?P<i>[ ]*)# Deterministic layout: four nodes on row one,\n'
    r'[ ]*# and the remaining nodes on row two\.\n'
    r'[ ]*column = index % 4\n'
    r'[ ]*row = index // 4\n'
    r'\n'
    r'[ ]*component\["pos"\] = \[\n'
    r'[ ]*40 \+ column \* 180,\n'
    r'[ ]*180 \+ row \* 180\n'
    r'[ ]*\]\n'
    r'[ ]*component\["size"\] = \[138, 68\]',
    re.MULTILINE,
)

replacement = (
    r'\g<i># Deterministic layout: three nodes per row with wider gaps.\n'
    r'\g<i>column = index % 3\n'
    r'\g<i>row = index // 3\n'
    r'\n'
    r'\g<i>component["pos"] = [40 + column * 300, 100 + row * 220]\n'
    r'\g<i>component["size"] = [180, 76]'
)

updated, count = pattern.subn(replacement, source, count=1)

if count != 1:
    raise SystemExit("STOP: Layout block did not match. Original file unchanged.")

# Update only the runtime canvas dimensions, not the JSON template.
old_canvas = 'meta["viewBox"] = [1120, 520]'
if old_canvas not in updated:
    raise SystemExit("STOP: Runtime viewBox line not found. Original file unchanged.")

updated = updated.replace(old_canvas, 'meta["viewBox"] = [1050, 700]', 1)

# Validate syntax before writing.
compile(updated, str(path), "exec")
path.write_text(updated, encoding="utf-8")

print("SUCCESS: Layout updated.")
print("Layout: 3 nodes per row, 300-unit horizontal spacing.")
print("Canvas: 1050 x 700.")
print("Connection-normalization code was not changed.")
