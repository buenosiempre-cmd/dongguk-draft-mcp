"""Creates a demonstration manifest pointing only to the included example card."""

import hashlib, json
from pathlib import Path

root = Path(__file__).resolve().parent
s = json.loads((root / "sources.example.json").read_text(encoding="utf-8"))["team"]
s["root"] = str(root)
s["cards"]["R01"].update(
    approved=True, sha256=hashlib.sha256((root / "R01.md").read_bytes()).hexdigest()
)
out = root.parent / "local-config/demo.json"
out.parent.mkdir(exist_ok=True)
out.write_text(json.dumps({"team": s}, ensure_ascii=False), encoding="utf-8")
print(out)
