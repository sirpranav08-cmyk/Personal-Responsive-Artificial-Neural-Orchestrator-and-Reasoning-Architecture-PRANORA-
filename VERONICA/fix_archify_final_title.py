
from pathlib import Path
import shutil

path = Path("tools/registry.py")
source = path.read_text(encoding="utf-8")

old = '''                title = str(
                    meta.get("title", "Custom Architecture")
                ).strip() or "Custom Architecture"
'''

new = r'''                title = str(meta.get("title", "")).strip()

                # Never allow model template placeholders to become
                # the visible title or output filename.
                if (
                    not title
                    or re.search(
                        r"REPLACE_WITH_REQUEST_SPECIFIC_TITLE"
                        r"|request[_ -]?specific[_ -]?title"
                        r"|user'?s system description",
                        title,
                        flags=re.IGNORECASE,
                    )
                ):
                    title = description.strip()
                    title = re.sub(
                        r"^(?:veronica[\s,]+)?"
                        r"(?:please\s+)?"
                        r"(?:create|generate|make|build)\s+"
                        r"(?:me\s+)?(?:an?\s+)?"
                        r"(?:architecture\s+diagram\s+for\s+|diagram\s+for\s+)?",
                        "",
                        title,
                        flags=re.IGNORECASE,
                    )
                    title = re.sub(
                        r"\s+(?:using\s+Archify"
                        r"(?:\s+and\s+open\s+it\s+in\s+Chrome)?"
                        r"|and\s+open\s+it\s+in\s+Chrome)\s*$",
                        "",
                        title,
                        flags=re.IGNORECASE,
                    )
                    title = re.sub(r"\s+", " ", title).strip(" .,:-")

                if not title:
                    title = "Custom Architecture"

                title = title[:80].rstrip()
'''

count = source.count(old)
if count != 1:
    raise SystemExit(
        f"Patch cancelled: expected one title block, found {count}. "
        "Original file unchanged."
    )

backup = Path("tools/registry.py.before_final_title_fix.bak")
shutil.copy2(path, backup)
path.write_text(source.replace(old, new, 1), encoding="utf-8")

print("Final title fix applied.")
print(f"Backup: {backup}")
