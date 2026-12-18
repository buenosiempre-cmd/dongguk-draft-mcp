"""로컬에서 선택한 공개 검색만 연결한다. 인증정보를 읽지 않는다."""

from pathlib import Path
import hashlib
import json

ROOT = Path(__file__).resolve().parent
RULES = "https://dgu.kr-univ-rules.com/mcp/rules"
FINANCE = "https://finance.kr-univ-rules.com/mcp/public"


def manifest():
    def read(url, tool, param, **extra):
        return dict(url=url, tool=tool, param=param, reviewed_read_only=True, **extra)

    card = ROOT / "R01.md"
    return {
        "rules": read(RULES, "lookup_dongguk_rule", "query", date_param="as_of"),
        "citations": read(RULES, "verify_rule_citations", "text"),
        "finance": read(FINANCE, "search_finance_manual", "query"),
        "team": {
            "root": str(ROOT),
            "cards": {
                "R01": {
                    "filename": card.name,
                    "version": "demo-0.1",
                    "sha256": "7bf56d1da447f51846d45841881b38d9913e0d873119c8904fa1db3f7ee9d659",
                    "approved": True,
                }
            },
        },
    }


if __name__ == "__main__":
    target = ROOT.parent / "local-config/public.json"
    target.parent.mkdir(exist_ok=True)
    cfg = manifest()
    if (
        hashlib.sha256((ROOT / "R01.md").read_bytes()).hexdigest()
        != cfg["team"]["cards"]["R01"]["sha256"]
    ):
        raise SystemExit("시연 카드가 바뀌어 설정을 만들지 않았습니다.")
    with target.open("x", encoding="utf-8") as out:
        json.dump(cfg, out, ensure_ascii=False, indent=2)
    print(target)
