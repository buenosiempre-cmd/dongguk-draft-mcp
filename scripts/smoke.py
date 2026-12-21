"""설치한 stdio 서버 한 개를 격리된 출력 위치에서 점검한다. 외부 조회는 --public에서만 수행한다."""

import argparse
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent.parent


async def run(public):
    config = json.loads((ROOT / "local-config/mcp.json").read_text(encoding="utf-8"))[
        "mcpServers"
    ]["dongguk-draft"]
    with TemporaryDirectory() as folder:
        config.setdefault("env", {})["DGD_HOME"] = folder
        async with (
            stdio_client(StdioServerParameters(**config)) as (r, w),
            ClientSession(r, w) as s,
        ):
            await s.initialize()
            tools = sorted(t.name for t in (await s.list_tools()).tools)
            assert "draft_bundle" in tools and "draft_guide" in tools
            print("stdio", len(tools), tools)

            async def call(tool, **args):
                result = await s.call_tool(tool, args)
                assert not result.isError, tool
                return result.structuredContent

            d = await call(
                "draft_template",
                code="G11",
                values={
                    "건명": "교육 수요 조사",
                    "수신자": "수신자 참조",
                    "제출 방법": "그룹웨어 회신",
                    "붙임": "교육 수요 조사서 1부",
                },
            )
            req = await call("draft_create", draft=d["draft"])
            assert (
                len(req["files"]) == 3 and "[제출 기한]" in req["review"]["unresolved"]
            )
            report = req["review"]
            assert report["groupware_fields"]["body"] == "본문.hwpx"
            assert set(report["layout"]) == {"기안문.hwpx", "본문.hwpx"}
            if req["previews"]:
                assert Path(req["previews"][0]).is_file()
            print("G11", len(req["files"]), "files", report["layout"])
            if public:
                p = await call(
                    "draft_prepare",
                    code="G11",
                    rule_keyword="문서규정 제13조",
                    finance_keyword="증빙",
                    team_card="R01",
                )
                status = {k: v["status"] for k, v in p["candidates"].items()}
                print("providers", status)
                assert status == {
                    "rules": "returned",
                    "finance": "returned",
                    "team": "reference_only",
                }
                c = await call(
                    "draft_lookup",
                    source="citations",
                    query="「문서규정」 제13조, 제14조, 제15조, 제18조 및 「위임전결규정」 제6조, 제7조",
                )
                assert c["status"] == "returned"
                print("citations", c["excerpt"].splitlines()[0])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--public", action="store_true")
    asyncio.run(run(parser.parse_args().public))
