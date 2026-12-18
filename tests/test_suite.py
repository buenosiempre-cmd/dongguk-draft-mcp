from __future__ import annotations
import unittest, os, sys, tempfile, io, zipfile, json, asyncio, time, hashlib, base64
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
from server import *
from reuse import read_input, xml, encode
from writer import *
from sources import local_card, execute
from starlette.testclient import TestClient
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

sample = json.loads((BASE / "samples/pilot.json").read_text("utf-8"))


def tx(b):
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        return "".join(xml(z.read("Contents/section0.xml")).itertext())


class Suite(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name)
        p = patch.dict(os.environ, {"DGD_HOME": t.name})
        p.start()
        self.addCleanup(p.stop)
        (self.tmp / "input").mkdir()

    def test_19_templates(self):
        for code in template():
            a = Draft(**template(code)["draft"])
            self.assertTrue(review(a)["unresolved"])
            make(a)

    def test_money(self):
        self.assertEqual(money(113560), "금113,560원(금일십일만삼천오백육십원)")
        self.assertEqual(money(100000001), "금100,000,001원(금일억일원)")
        self.assertEqual(money(0), "금0원(금영원)")

    def test_review(self):
        d = Draft(
            title="x",
            body="2026. 12. 16.(목) 금110원(금십원) [확인 필요]",
            required=["finance"],
        )
        r = review(d)
        self.assertEqual(len(r["errors"]), 2)
        self.assertIn("finance", str(r))
        self.assertRaises(ValueError, make, d)

    def test_evidence(self):
        d = Draft(
            title="t",
            body="b",
            evidence=[
                dict(source=s, ref=s, locator="1", claim=s, topic="기한")
                for s in ["team", "finance"]
            ],
        )
        self.assertIn("대조 필요", str(review(d)))
        self.assertNotIn("finance", tx(make(d)[0]["기안문.hwpx"]))

    def test_protect(self):
        # Build an impossible date prefix to exercise the identifier pattern.
        synthetic_id = "000000" + "-" + "1" + "0" * 6
        self.assertRaises(ValueError, make, Draft(title="x", body=synthetic_id))
        self.assertRaises(ValueError, read_input, "../template.hwpx")
        self.assertRaises(ValueError, make, Draft(title="x", body="|a|b|\n|1|2|3|"))

    def test_file(self):
        files, r = make(Draft(**sample))
        self.assertIn("내부결재", tx(files["기안문.hwpx"]))
        self.assertNotIn("내부결재", tx(files["본문.hwpx"]))
        self.assertEqual(tx(files["본문.hwpx"]).count("끝."), 1)
        normal = make(
            Draft(**json.loads((BASE / "samples/normal.json").read_text("utf-8")))
        )[0]
        self.assertNotIn("본문.hwpx", normal)
        self.assertNotIn("끝.", tx(normal["문서.hwpx"]))

    def test_update(self):
        doc = render(Draft(title="T", body="**기존**제목 내용"))
        p = self.tmp / "input" / "원문.hwpx"
        p.write_bytes(doc)
        files, _ = reuse(p.name, {"기존제목": "변경"}, False)
        self.assertIn("변경 내용", tx(files["수정본.hwpx"]))
        self.assertEqual(doc, p.read_bytes())
        self.assertRaises(ValueError, reuse, p.name, {}, True)
        self.assertRaises(ValueError, reuse, p.name, {"없는 항목": "교체"}, False)

    def test_body(self):
        d = render(
            Draft(title="상단제목", body="머리말\n|항목|대상|\n|자료|실제 내용|")
        )
        z = zipfile.ZipFile(io.BytesIO(d))
        files = {k: z.read(k) for k in z.namelist()}
        k = "Contents/section0.xml"
        root = xml(files[k])
        cell = root.findall(".//{*}tc")[-1]
        cell.set("name", "body")
        files[k] = encode(root)
        p = self.tmp / "input" / "양식.hwpx"
        p.write_bytes(write_zip(files))
        out = reuse(p.name, {}, True)[0]["본문.hwpx"]
        self.assertEqual(tx(out), "실제 내용")
        self.assertNotIn(
            "상단제목",
            str(zipfile.ZipFile(io.BytesIO(out)).read("Preview/PrvText.txt").decode()),
        )

    def test_team(self):
        f = self.tmp / "ex.md"
        f.write_text("가상 참고자료", encoding="utf-8")
        cfg = {
            "root": str(self.tmp),
            "cards": {
                "R": {
                    "approved": True,
                    "version": "v1",
                    "filename": f.name,
                    "sha256": hashlib.sha256(f.read_bytes()).hexdigest(),
                }
            },
        }
        self.assertEqual(local_card("R", cfg)["status"], "reference_only")
        f.write_text("x")
        self.assertIn("changed", local_card("R", cfg)["status"])

    def test_lookup(self):
        class Provider:
            async def initialize(self):
                pass

            async def list_tools(self):
                return SimpleNamespace(
                    tools=[
                        SimpleNamespace(
                            name="read",
                            annotations=None,
                            inputSchema={"properties": {"keyword": {"type": "string"}}},
                        )
                    ]
                )

            async def call_tool(self, k, args):
                assert args == {"keyword": "문서규정"}
                return SimpleNamespace(
                    isError=False, content=[SimpleNamespace(text="예시 결과")]
                )

        cfg = dict(tool="read", param="keyword", reviewed_read_only=True)
        self.assertEqual(
            asyncio.run(execute(Provider(), cfg, "문서규정", ""))["status"], "returned"
        )
        self.assertEqual(
            asyncio.run(execute(Provider(), cfg, "문서규정", "2026-01-01"))["status"],
            "date_not_supported",
        )
        self.assertEqual(
            asyncio.run(execute(Provider(), dict(cfg, tool="wrong"), "문서규정", ""))[
                "status"
            ],
            "tool_missing",
        )

    def test_stdio(self):
        async def job():
            sp = StdioServerParameters(
                command=sys.executable,
                args=[str(BASE / "server.py")],
                env={"DGD_HOME": str(self.tmp)},
            )
            async with stdio_client(sp) as (r, w), ClientSession(r, w) as s:
                await s.initialize()
                names = {x.name for x in (await s.list_tools()).tools}
                self.assertIn("draft_reuse", names)
                out = await s.call_tool("draft_create", {"draft": sample})
                self.assertFalse(out.isError, out.content)
                self.assertTrue(
                    Path(out.structuredContent["files"][0]["path"]).is_file()
                )

        asyncio.run(job())

    def test_prepare(self):
        with patch.dict(os.environ, {"DGD_SOURCES": ""}):
            r = asyncio.run(
                build().call_tool(
                    "draft_prepare",
                    dict(
                        code="G11",
                        rule_keyword="문서규정",
                        finance_keyword="자료 요청",
                        team_card="R1",
                    ),
                )
            )[1]
            self.assertEqual(len(r["candidates"]), 3)
            self.assertTrue(
                all(i["status"] == "not_configured" for i in r["candidates"].values())
            )
            self.assertFalse(r["verified"])

    def test_form(self):
        d = render(Draft(title="제목", body="| 항목 | 값 |\n| 날짜 | 대기 |"))
        z = zipfile.ZipFile(io.BytesIO(d))
        files = {k: z.read(k) for k in z.namelist()}
        k = "Contents/section0.xml"
        root = xml(files[k])
        cells = root.findall(".//{*}tc")
        cells[-1].set("name", "교육일")
        cells[0].set("name", "결재자")
        files[k] = encode(root)
        p = self.tmp / "input" / "신청서.hwpx"
        p.write_bytes(write_zip(files))
        from reuse import fields, fill

        self.assertEqual(len(fields(p.name)["cells"]), 2)
        out = fill(p.name, {"교육일": "2026. 12. 16."})[0]["작성본.hwpx"]
        self.assertIn("2026. 12. 16.", tx(out))
        self.assertIn("대기", tx(p.read_bytes()))
        self.assertRaises(ValueError, fill, p.name, {"결재자": "x"})
        self.assertRaises(ValueError, fill, p.name, {"없는칸": "y"})

    def test_guide(self):
        from workflow import GUIDES, guide

        for k in GUIDES:
            self.assertFalse(guide(k)["action_executed"])
            self.assertIsNone(guide(k)["approval_authority"])

    def test_expire(self):
        c = Cache()
        with patch("server.time.monotonic", return_value=0):
            key = c.add("A", {"f": b"x"})[0][0]
        with patch("server.time.monotonic", return_value=610):
            self.assertIsNone(c.fetch("A", key))

    def test_remote(self):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        f = self.tmp / "public.pem"
        f.write_bytes(
            key.public_key().public_bytes(
                Encoding.PEM, PublicFormat.SubjectPublicKeyInfo
            )
        )
        base = "https://draft.example.org"
        iss = "https://id.example.org"
        os.environ.update(DGD_BASE=base, DGD_ISSUER=iss, DGD_PUBLIC_KEY=str(f))

        def auth(who="a", scope=SCOPE, aud=base + "/mcp"):
            token = jwt.encode(
                dict(
                    iss=iss,
                    sub=who,
                    scope=scope,
                    aud=aud,
                    client_id="local-test",
                    iat=int(time.time()),
                    exp=int(time.time()) + 100,
                ),
                key,
                algorithm="RS256",
            )
            return {
                "Authorization": "Bearer " + token,
                "Accept": "application/json, text/event-stream",
            }

        with TestClient(remote_app(), base_url=base) as c:

            def rpc(method, params, h):
                return c.post(
                    "/mcp",
                    headers=h,
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": method,
                        "params": params,
                    },
                )

            self.assertEqual(
                c.get("/.well-known/oauth-protected-resource/mcp").status_code, 200
            )
            for bad in [{}, auth(aud="other"), auth(scope="other")]:
                self.assertIn(rpc("tools/list", {}, bad).status_code, (401, 403))
            tools = rpc("tools/list", {}, auth()).json()["result"]["tools"]
            for hidden in ("draft_reuse", "draft_fields", "draft_fill"):
                self.assertNotIn(hidden, [x["name"] for x in tools])

            def call(n, a, h):
                return rpc("tools/call", {"name": n, "arguments": a}, h).json()[
                    "result"
                ]

            made = call("draft_create", {"draft": sample}, auth())
            self.assertFalse(made["isError"], made["content"])
            file = made["structuredContent"]["files"][0]
            url = file["url"]
            arg = {"file_id": file["file_id"]}
            self.assertEqual(c.get(url).status_code, 401)
            self.assertEqual(c.get(url, headers=auth("b")).status_code, 404)
            self.assertEqual(c.get(url, headers=auth(scope="other")).status_code, 401)
            self.assertTrue(call("draft_get_file", arg, auth("b"))["isError"])
            data = c.get(url, headers=auth()).content
            check(data)
            got = call("draft_get_file", arg, auth())
            self.assertEqual(
                data, base64.b64decode(got["content"][1]["resource"]["blob"])
            )
            call("draft_forget", arg, auth())
            self.assertEqual(c.get(url, headers=auth()).status_code, 404)

    def test_protected_reuse(self):
        source = render(Draft(title="실습", body="|유형|구분|\n|표시|고정문구|"))
        k = "Contents/section0.xml"
        with zipfile.ZipFile(io.BytesIO(source)) as z:
            files = {n: z.read(n) for n in z.namelist()}
        root = xml(files[k])
        cell = root.findall(".//{*}tc")[-1]
        cell.set("name", "결재선")
        files[k] = encode(root)
        p = self.tmp / "input" / "보호양식.hwpx"
        p.write_bytes(write_zip(files))
        self.assertRaises(ValueError, reuse, p.name, {"고정문구": "바꿈"}, False)
        self.assertRaises(ValueError, fill, p.name, {"결재선": "바꿈"})
        result = reuse(p.name, {"표시": "문구"}, False)[1]
        self.assertEqual(
            result["structure"][0]["before"], result["structure"][0]["after"]
        )

    def test_request(self):
        result = template(
            "G11",
            {
                "건명": "교육 수요 조사",
                "수신자": "수신자 참조",
                "제출 방법": "그룹웨어 회신",
                "붙임": "교육 수요 조사서 1부",
                "오타": "값",
            },
        )
        self.assertEqual(result["unused"], ["오타"])
        doc = Draft(**result["draft"])
        self.assertIn("[제출 기한]", review(doc)["unresolved"])
        self.assertIn("그룹웨어 회신", doc.body)
        self.assertEqual(doc.recipient, "수신자 참조")
        self.assertIn("붙임  교육 수요 조사서 1부.  끝.", tx(make(doc)[0]["본문.hwpx"]))

    def test_table_layout(self):
        doc = Draft.model_validate_json((BASE / "samples/settlement.json").read_bytes())
        files, r = make(doc)
        for key in ["기안문.hwpx", "본문.hwpx"]:
            with zipfile.ZipFile(io.BytesIO(files[key])) as z:
                self.assertIn("맑은 고딕", z.read("Contents/header.xml").decode())
                root = xml(z.read("Contents/section0.xml"))
            tbl = root.find(".//{*}tbl")
            sizes = [
                int(c.get("width"))
                for c in tbl.findall("./{*}tr")[0].findall(".//{*}cellSz")
            ]
            self.assertEqual(sum(sizes), int(tbl.find("./{*}sz").get("width")))
            self.assertNotEqual(sizes[0], sizes[1])
            p = next(p for p in root if "(단위:" in "".join(p.itertext()))
            self.assertEqual(p.get("paraPrIDRef"), "28")
            self.assertEqual(tx(files[key]).count("끝."), 1)
        self.assertEqual(r["tables"][0]["count_difference"], 0)
        self.assertEqual(
            [c["expected_difference"] for c in r["tables"][0]["columns"]], [0] * 4
        )

    def test_wrong_total(self):
        d = Draft(
            title="자료",
            body=[
                dict(
                    rows=[
                        ["항목", "금액"],
                        ["하나", "1,000"],
                        ["둘", "-100"],
                        ["합계", "890"],
                    ],
                    expected_count=3,
                    expected_totals={"금액": 920},
                )
            ],
        )
        t = review(d)["tables"][0]
        self.assertEqual(t["count_difference"], -1)
        self.assertEqual(t["columns"][0]["expected_difference"], -20)
        self.assertEqual(t["columns"][0]["displayed_difference"], 10)
        self.assertRaises(ValueError, make, d)

    def test_subtotal(self):
        d = Draft(title="공통", body="|분류|합산|\n|가|4|\n|소계|4|\n|합계|4|")
        self.assertFalse(review(d)["tables"][0]["checked"])
        self.assertIn("미확인", str(review(d)["warnings"]))

    def test_partial_table(self):
        d = Draft(title="내용", body="항목\t금액\n교재비\t")
        text = tx(make(d)[0]["본문.hwpx"])
        self.assertEqual(text.count("이하 빈칸"), 1)
        self.assertNotIn("끝.", text)
        other = Draft(title="내용", body="|항목|금액|\n|교재비|5|")
        self.assertTrue(tx(make(other)[0]["본문.hwpx"]).endswith("  끝."))
        self.assertRaises(
            ValueError, make, Draft(title="내용", body="|항목|금액|\n|이하 빈칸|5|")
        )

    def test_table_break(self):
        d = Draft(
            title="기록",
            body=[
                "내용",
                dict(
                    unit="건",
                    rows=[["분류", "건수"]] + [[str(i), "1"] for i in range(16)],
                ),
            ],
        )
        t = tx(make(d)[0]["본문.hwpx"])
        self.assertEqual(t.count("(단위: 건)"), 2)
        self.assertEqual(t.count("분류건수"), 2)
        self.assertEqual(t.count("끝."), 1)

    def test_review_reuse(self):
        d = Draft(
            title="조사",
            body="2025년 자료 [붙임2]를 25:10에 제출합니다.",
            attachments=["목록 1부"],
            as_of="2026-12-16",
        )
        r = review(d)
        self.assertIn("2025", str(r["warnings"]))
        self.assertNotIn("[붙임2]", r["unresolved"])
        self.assertEqual(len(r["errors"]), 2)
        self.assertRaises(ValueError, make, d)
        self.assertRaises(ValueError, make, Draft(title="조사", body="조사\n내용"))
        self.assertRaises(
            ValueError, make, Draft(title="조사", body="전결권자: [직위]\n기타 내용")
        )

    def test_bundle(self):
        drafts = [
            Draft(**d) for d in json.loads((BASE / "samples/bundle.json").read_text())
        ]
        files, r = bundle(drafts)
        self.assertEqual(len(files), 7)
        self.assertFalse(r["action_executed"])
        self.assertNotIn("교육 수요 조사서", tx(files["제1안_본문.hwpx"]))
        self.assertIn("교육 수요 조사서", tx(files["제2안_본문.hwpx"]))
        self.assertNotIn("수신자 참조", tx(files["제2안_본문.hwpx"]))
        self.assertRaises(ValueError, bundle, drafts[:1])
        self.assertRaises(
            ValueError, bundle, [drafts[0], Draft(title="표", body="|a|b|")]
        )
        self.assertFalse((self.tmp / "output").exists())

    def test_guidance_has_limits(self):
        from workflow import GUIDES

        for stage in GUIDES:
            r = guide(stage)
            self.assertFalse(r["current_ui_checked"])
            self.assertTrue(r["unconfirmed"])
            self.assertTrue(r["evidence"])

    def test_structured_mcp(self):
        async def go():
            app = build()
            drafts = json.loads((BASE / "samples/bundle.json").read_text())
            a = await app.call_tool("draft_bundle", {"drafts": drafts})
            self.assertEqual(len(a[1]["files"]), 7)
            d = json.loads((BASE / "samples/settlement.json").read_text())
            result = await app.call_tool("draft_review", {"draft": d})
            self.assertEqual(
                result[1]["tables"][0]["columns"][-1]["calculated"], 118000
            )
            result = await app.call_tool(
                "draft_prepare", {"code": "G11", "values": {"제출 방법": "회신"}}
            )
            self.assertIn("회신", result[1]["outline"]["draft"]["body"])

        asyncio.run(go())

    def test_public_limits(self):
        query = "수신자\n제목\n공문 원고"
        with self.assertRaises(ValueError):
            asyncio.run(lookup("rules", query))
        with patch(
            "sources.config", return_value={"finance": {"reviewed_read_only": True}}
        ):
            self.assertEqual(
                asyncio.run(lookup("finance", "공문", "2026-12-16"))["status"],
                "date_not_supported",
            )
        with patch(
            "sources.config", return_value={"finance": {"reviewed_read_only": False}}
        ):
            self.assertEqual(
                asyncio.run(lookup("finance", "공문"))["status"], "not_approved"
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
