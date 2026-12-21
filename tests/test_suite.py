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

    def test_default_groupware_header_and_body(self):
        draft = Draft(
            title="교육 계획",
            recipient="총무처장(총무팀장)",
            via="기획처장",
            body="1. 추진 목적\n2. 추진 일정",
            attachments=["교육 계획서 1부"],
        )
        files, report = make(draft)
        self.assertEqual(json.loads(files["검토.json"]), report)
        self.assertEqual(report["groupware_fields"]["body"], "본문.hwpx")
        self.assertEqual(report["rules"]["effective"], "2026-09-23")
        self.assertEqual(set(report["layout"]), {"기안문.hwpx", "본문.hwpx"})
        with zipfile.ZipFile(io.BytesIO(files["기안문.hwpx"])) as z:
            root = xml(z.read("Contents/section0.xml"))
        cells = {
            c.get("name"): "".join(c.itertext())
            for c in root.findall(".//{*}tc")
            if c.get("name")
        }
        self.assertEqual(
            cells,
            {
                "organ": "동국대학교",
                "doctitle": draft.title,
                "via": draft.via,
                "recipient": draft.recipient,
            },
        )
        self.assertEqual(
            tx(files["본문.hwpx"]),
            "1. 추진 목적2. 추진 일정붙임  교육 계획서 1부.  끝.",
        )

    def test_approval_style_checks(self):
        draft = Draft(
            title="교육 자료 제출 요청",
            body="1. 대상\n3. 2026년 12월 1일 13시 30분\n1) 예상 경비 1,000원",
        )
        warnings = " ".join(review(draft)["warnings"])
        for finding in (
            "항목 순서",
            "항목 단계",
            "날짜 표기",
            "시각 표기",
            "금액 확인",
            "제출 기한",
            "제출 방법",
        ):
            self.assertIn(finding, warnings)
        valid = Draft(
            title="정산",
            body="1. 근거\n가. 기준\n나. 기간\n2. 내용\n가. 결과\n나. 후속 조치",
        )
        self.assertNotIn("제14조", str(review(valid)["warnings"]))

    def test_visual_review_limits(self):
        draft = Draft(title="자료", body="자료를 제출합니다.")
        with patch("approval_review.render_pages", side_effect=FileNotFoundError):
            result = create(draft)
        self.assertEqual(result["previews"], [])
        self.assertEqual(result["review"]["layout"]["본문.hwpx"]["status"], "미검증")
        self.assertEqual(result["review"]["state"], "확인 필요")
        svg = b'<svg viewBox="0 0 100 100"><text x="98" y="15" textLength="20">test</text></svg>'
        with patch(
            "approval_review.render_pages",
            return_value=[svg, b'<svg viewBox="0 0 100 100"/>'],
        ):
            report = review_draft(draft)
        warnings = " ".join(report["warnings"])
        for finding in ("용지 밖", "빈 쪽", "원고 문자", "쪽수가 다릅니다"):
            self.assertIn(finding, warnings)
        self.assertEqual(report["layout"]["기안문.hwpx"]["status"], "확인 필요")

    def test_local_rendered_review(self):
        from approval_review import render_pages

        draft = Draft(title="자료 <확인>", body="1. 준비\n2. 결과")
        try:
            render_pages(render(draft))
        except FileNotFoundError:
            self.skipTest("Kordoc 미설치")
        result = create(draft)
        (preview,) = result["previews"]
        html = Path(preview).read_text()
        self.assertIn("자료 &lt;확인&gt;", html)
        self.assertEqual(html.count("<img "), 2)
        self.assertTrue(
            all(
                r["status"] == "자동 검사 통과"
                for r in result["review"]["layout"].values()
            ),
            result["review"]["layout"],
        )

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
                self.assertIn("layout", out.structuredContent["review"])
                attachment = json.loads((BASE / "samples/attachment.json").read_bytes())
                out = await s.call_tool("draft_create", {"draft": attachment})
                self.assertFalse(out.isError)
                path = Path(out.structuredContent["files"][0]["path"])
                self.assertEqual(path.name, "문서.hwpx")
                self.assertIn("붙임 7", tx(path.read_bytes()))

                attachment["document_style"]["page_margin_left_mm"] = 12.5
                out = await s.call_tool("draft_create", {"draft": attachment})
                self.assertFalse(out.isError, out.content)
                path = Path(out.structuredContent["files"][0]["path"])
                with zipfile.ZipFile(path) as z:
                    section = xml(z.read("Contents/section0.xml"))
                self.assertEqual(
                    section.find(".//{*}pagePr/{*}margin").get("left"), "3543"
                )
                self.assertEqual(section.find(".//{*}tbl/{*}sz").get("width"), "50316")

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
        d = render(
            Draft(title="제목", body="| 항목 | 값 |\n| 날짜 | 대기 |"), only=True
        )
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
                "관련 문서": "[붙임1]",
                "제출 방법": "그룹웨어 회신",
                "붙임": "교육 수요 조사서 1부",
                "오타": "값",
            },
        )
        self.assertEqual(result["unused"], ["오타"])
        doc = Draft(**result["draft"])
        self.assertIn("[제출 기한]", review(doc)["unresolved"])
        self.assertIn("1. **관련 근거** [붙임1]", doc.body)
        self.assertNotIn("[붙임1]", review(doc)["unresolved"])
        self.assertIn("그룹웨어 회신", doc.body)
        self.assertEqual(doc.recipient, "수신자 참조")
        self.assertIn("붙임  교육 수요 조사서 1부.  끝.", tx(make(doc)[0]["본문.hwpx"]))

    def test_request_attachment_heading_and_compact_rows(self):
        from hwpx.layout.pages import estimate_layout

        draft = Draft.model_validate_json(
            (BASE / "samples/request-compact.json").read_bytes()
        )
        draft.body[3].cell_line_spacing_pct = None
        draft.body[3].cell_padding_v = None
        files, report = make(draft)
        self.assertNotIn("[붙임7]", report["unresolved"])
        for filename in ("기안문.hwpx", "본문.hwpx"):
            with (
                self.subTest(filename=filename),
                zipfile.ZipFile(io.BytesIO(files[filename])) as z,
            ):
                header = xml(z.read("Contents/header.xml"))
                section = xml(z.read("Contents/section0.xml"))
                chars = {p.get("id"): p for p in header.findall(".//{*}charPr")}
                heading = next(
                    p
                    for p in section.findall("./{*}p")
                    if "".join(p.itertext()) == "1. 관련 근거 [붙임7]"
                )
                runs = heading.findall("./{*}run[{*}t]")
                self.assertEqual(
                    ["".join(run.itertext()) for run in runs],
                    ["1. 관련 근거", " [붙임7]"],
                )
                self.assertIsNotNone(
                    chars[runs[0].get("charPrIDRef")].find("./{*}bold")
                )
                self.assertIsNone(chars[runs[1].get("charPrIDRef")].find("./{*}bold"))
                table = section.find('.//{*}tbl[@colCnt="3"]')
                rows = table.findall("./{*}tr")[1:]
                self.assertEqual(
                    [
                        {
                            cell.get("height")
                            for cell in row.findall("./{*}tc/{*}cellSz")
                        }
                        for row in rows
                    ],
                    [
                        {"3130"},
                        {"3130"},
                        {"4460"},
                        {"3130"},
                        {"3130"},
                        {"3130"},
                        {"3130"},
                    ],
                )
                self.assertEqual(estimate_layout(files[filename]).estimate.pages, 1)

    def test_duplicate_attachment_note_removed_only_below_matching_heading(self):
        body = (
            "## 1. 관련 근거 [붙임1]\n\n※ 상세 내용은 붙임1 참조.\n"
            "※ 상세 내용은 [붙임2] 참조\n"
            "※ 상세 내용은 붙임1 참조 후 별도 확인\n"
            "2. 요청사항\n※ 상세 내용은 붙임1 참조."
        )
        draft = Draft(
            title="자료 요청", body=body, attachments=["작성 기준 1부", "신청서 1부"]
        )
        data = make(draft)[0]["본문.hwpx"]
        content = tx(data)
        self.assertEqual(content.count("※ 상세 내용은 붙임1 참조."), 1)
        self.assertIn("※ 상세 내용은 [붙임2] 참조", content)
        self.assertIn("※ 상세 내용은 붙임1 참조 후 별도 확인", content)
        self.assertIn("2. 요청사항※ 상세 내용은 붙임1 참조.", content)

    def test_table_layout(self):
        doc = Draft.model_validate_json((BASE / "samples/settlement.json").read_bytes())
        files, r = make(doc)
        for key in ["기안문.hwpx", "본문.hwpx"]:
            with zipfile.ZipFile(io.BytesIO(files[key])) as z:
                self.assertIn("맑은 고딕", z.read("Contents/header.xml").decode())
                root = xml(z.read("Contents/section0.xml"))
            tbl = root.find('.//{*}tbl[@colCnt="5"]')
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

    def test_document_attachment_styles(self):
        def text_of(node):
            return "".join(node.itertext())

        source = Draft.model_validate_json(
            (BASE / "samples/attachment.json").read_bytes()
        )
        files, review_result = make(source)
        self.assertEqual(review_result["unresolved"], ["미확인"])
        with zipfile.ZipFile(io.BytesIO(files["문서.hwpx"])) as z:
            head = xml(z.read("Contents/header.xml"))
            sect = xml(z.read("Contents/section0.xml"))
            preview = z.read("Preview/PrvText.txt").decode()
        chars = {n.get("id"): n for n in head.findall(".//{*}charPr")}
        paras = {n.get("id"): n for n in head.findall(".//{*}paraPr")}
        top = sect.findall("./{*}p")
        labels = [text_of(n) for n in top[:4]]
        self.assertEqual(
            labels, ["붙임 7", "연말정산 자료 대조 안내", "(작성 예시)", "1. 검토 방법"]
        )
        title = top[1].find("./{*}run")
        self.assertEqual(chars[title.get("charPrIDRef")].get("height"), "1700")
        title_style = paras[top[1].get("paraPrIDRef")]
        self.assertEqual(title_style.find("./{*}align").get("horizontal"), "CENTER")
        heading_style = paras[top[3].get("paraPrIDRef")]
        self.assertEqual(
            heading_style.find("./{*}breakSetting").get("keepWithNext"), "1"
        )
        self.assertEqual(
            [e.get("value") for e in heading_style.findall(".//{*}prev")],
            ["800", "800"],
        )
        self.assertEqual(
            [e.get("value") for e in heading_style.findall(".//{*}next")],
            ["300", "300"],
        )
        by_text = {
            n.find("./{*}t").text: n
            for n in sect.findall(".//{*}run")
            if n.find("./{*}t") is not None
        }
        navy = chars[by_text["검토 기준"].get("charPrIDRef")]
        self.assertEqual(navy.get("textColor"), "#1F4E79")
        self.assertIsNotNone(navy.find("./{*}bold"))
        red = chars[by_text["미확인 항목은 별도로 표시합니다."].get("charPrIDRef")]
        self.assertEqual(red.get("textColor"), "#C00000")
        body_bold = chars[by_text["원자료와 대조"].get("charPrIDRef")]
        self.assertIsNotNone(body_bold.find("./{*}bold"))
        cell_p = (
            sect.findall(".//{*}tr")[1]
            .findall("./{*}tc")[1]
            .findall("./{*}subList/{*}p")
        )
        self.assertEqual(
            [text_of(n) for n in cell_p],
            ["검토 기준을 확인합니다.", "확인 결과를 기록합니다."],
        )
        self.assertEqual(
            {
                n.get("value")
                for n in paras[cell_p[0].get("paraPrIDRef")].findall(
                    ".//{*}lineSpacing"
                )
            },
            {"140"},
        )
        self.assertNotIn("[color=", preview)
        self.assertNotIn("**", preview)

    def test_document_paginates_at_row_boundaries(self):
        def text_of(node):
            return "".join(node.itertext())

        d = Draft(
            kind="document",
            title="참고 자료",
            body=[
                {
                    "rows": [["구분", "세부 내용"]]
                    + [[str(i), "하나\r\n\r\n셋"] for i in range(21)]
                }
            ],
        )

        def table_of(draft):
            with zipfile.ZipFile(io.BytesIO(make(draft)[0]["문서.hwpx"])) as z:
                return xml(z.read("Contents/section0.xml")).find(".//{*}tbl")

        table = table_of(d)
        self.assertEqual(table.get("rowCnt"), "22")
        self.assertEqual(table.get("repeatHeader"), "1")
        self.assertEqual(table.get("pageBreak"), "TABLE")
        self.assertEqual(table.find("./{*}pos").get("treatAsChar"), "0")
        self.assertEqual(table.find("./{*}pos").get("flowWithText"), "1")
        rows = table.findall("./{*}tr")
        first = rows[0].find("./{*}tc")
        self.assertEqual(first.get("header"), "1")
        data = rows[1].findall("./{*}tc")
        self.assertEqual(
            [n.get("height") for n in rows[1].findall(".//{*}cellSz")], ["5050", "5050"]
        )
        self.assertEqual(data[1].get("hasMargin"), "1")
        self.assertEqual(data[1].find("./{*}cellMargin").get("top"), "425")
        self.assertEqual(data[1].find("./{*}cellMargin").get("bottom"), "425")
        self.assertEqual(
            [text_of(n) for n in data[1].findall("./{*}subList/{*}p")],
            ["하나", "", "셋"],
        )
        from hwpx.layout.pages import estimate_layout

        layout = estimate_layout(make(d)[0]["문서.hwpx"])
        placed = layout.tables[0]
        self.assertFalse(placed.moved)
        self.assertEqual(placed.split, "rows")
        self.assertGreater(layout.estimate.pages, 1)
        data_rows = [row for row in placed.rows if row.row]
        self.assertEqual([row.row for row in data_rows], list(range(1, 22)))
        self.assertEqual(data_rows[0].page, 0)
        self.assertTrue(any(row.row == 0 and row.repeated for row in placed.rows))
        d.body[0].split_rows = True
        self.assertEqual(table_of(d).get("pageBreak"), "CELL")

    def test_document_table_overrides_and_heading_gap(self):
        d = Draft(
            kind="document",
            title="붙임 서식 시험",
            document_style={
                "attachment_number": 2,
                "subtitle": "가상 자료",
                "title_size_pt": 16.5,
                "cell_padding_v": 340,
                "cell_line_spacing_pct": 135,
                "table_heading_gap_pt": 7,
            },
            body=[
                {
                    "rows": [
                        ["A", "B", "C"],
                        ["1", "제32조제1항제4호\n둘째 문단", "3"],
                    ],
                    "col_aligns": ["center", "justify", "right"],
                },
                "## 다음 소제목",
                {
                    "rows": [["A", "B"], ["1", "4"]],
                    "cell_padding_v": 0,
                    "cell_line_spacing_pct": 145,
                    "col_aligns": ["left", "right"],
                },
                "마지막 문단",
            ],
        )
        with zipfile.ZipFile(io.BytesIO(make(d)[0]["문서.hwpx"])) as z:
            header = xml(z.read("Contents/header.xml"))
            section = xml(z.read("Contents/section0.xml"))
        para_styles = {p.get("id"): p for p in header.findall(".//{*}paraPr")}
        char_styles = {p.get("id"): p for p in header.findall(".//{*}charPr")}
        tables = section.findall(".//{*}tbl")
        self.assertEqual(
            [t.find("./{*}outMargin").get("bottom") for t in tables], ["700", "0"]
        )
        for table, aligns, padding, line_spacing, height in zip(
            tables,
            [["CENTER", "JUSTIFY", "RIGHT"], ["LEFT", "RIGHT"]],
            [340, 0],
            [135, 145],
            [3380, 1450],
        ):
            header_row, data_row = table.findall("./{*}tr")
            for row, row_aligns in [
                (header_row, ["CENTER"] * len(aligns)),
                (data_row, aligns),
            ]:
                for cell, align in zip(row.findall("./{*}tc"), row_aligns):
                    self.assertEqual(
                        cell.find("./{*}cellMargin").get("top"), str(padding)
                    )
                    for para in cell.findall("./{*}subList/{*}p"):
                        style = para_styles[para.get("paraPrIDRef")]
                        self.assertEqual(
                            style.find("./{*}align").get("horizontal"), align
                        )
                        breaking = style.find("./{*}breakSetting")
                        self.assertEqual(
                            breaking.get("breakNonLatinWord"), "BREAK_WORD"
                        )
                        self.assertEqual(breaking.get("breakLatinWord"), "KEEP_WORD")
                        self.assertEqual(
                            {
                                s.get("value")
                                for s in style.findall(".//{*}lineSpacing")
                            },
                            {str(line_spacing)},
                        )
            self.assertEqual(data_row.find(".//{*}cellSz").get("height"), str(height))
        top = section.findall("./{*}p")
        label, title, subtitle, heading = (
            top[j].find("./{*}run[{*}t]") for j in [0, 1, 2, 4]
        )
        effective = [
            char_styles[r.get("charPrIDRef")] for r in (label, title, subtitle, heading)
        ]
        self.assertEqual(
            [c.get("height") for c in effective], ["1000", "1650", "1000", "1200"]
        )
        self.assertEqual(
            [c.find("./{*}bold") is not None for c in effective],
            [True, True, False, True],
        )

    def test_merged_document_table_keeps_rows_and_text(self):
        d = Draft.model_validate_json(
            (BASE / "samples/attachment-rowspan.json").read_bytes()
        )
        files, review = make(d)
        self.assertEqual(review["tables"][0]["rows"], 3)
        with zipfile.ZipFile(io.BytesIO(files["문서.hwpx"])) as z:
            section = xml(z.read("Contents/section0.xml"))
        table = section.find(".//{*}tbl")
        header_row, first, second, last = table.findall("./{*}tr")
        anchor = first.find("./{*}tc")
        self.assertEqual(anchor.find("./{*}cellSpan").get("rowSpan"), "2")
        self.assertEqual(anchor.find("./{*}cellAddr").get("colAddr"), "0")
        self.assertEqual(
            [
                cell.find("./{*}cellAddr").get("colAddr")
                for cell in second.findall("./{*}tc")
            ],
            ["1", "2"],
        )
        self.assertEqual(
            int(anchor.find("./{*}cellSz").get("height")),
            sum(
                int(row.findall("./{*}tc")[-1].find("./{*}cellSz").get("height"))
                for row in (first, second)
            ),
        )
        self.assertEqual(
            [len(row.findall("./{*}tc")) for row in (header_row, first, second, last)],
            [3, 3, 2, 3],
        )
        for label in ["사전 확인", "누락된 항목", "완료 확인"]:
            self.assertEqual(tx(files["문서.hwpx"]).count(label), 1)
        self.assertEqual(
            {x.get("vertAlign") for x in section.findall(".//{*}tc/{*}subList")},
            {"CENTER"},
        )

    def test_cell_vertical_alignment_is_table_specific(self):
        d = Draft(
            kind="document",
            title="정렬 시험",
            body=[
                {"rows": [["A", "B"], ["C\nD", "E"]]},
                {"rows": [["A", "B"], ["C\nD", "E"]], "cell_valign": "top"},
                {"rows": [["A", "B"], ["C\nD", "E"]], "cell_valign": "bottom"},
            ],
        )
        files, _ = make(d)
        with zipfile.ZipFile(io.BytesIO(files["문서.hwpx"])) as z:
            section = xml(z.read("Contents/section0.xml"))
        for table, direction in zip(
            section.findall(".//{*}tbl"), ("CENTER", "TOP", "BOTTOM")
        ):
            self.assertEqual(
                {x.get("vertAlign") for x in table.findall(".//{*}tc/{*}subList")},
                {direction},
            )

    def test_row_span_invalid_geometry_is_rejected(self):
        rows = [["구분", "설명"], ["가", "하나"], ["", "둘"], ["", "셋"]]
        cases = [
            [{"row": 1, "col": 1, "span": 2}],
            [{"row": 2, "col": 3, "span": 2}],
            [{"row": 3, "col": 1, "span": 3}],
            [{"row": 2, "col": 2, "span": 2}],
            [{"row": 2, "col": 1, "span": 2}, {"row": 3, "col": 1, "span": 2}],
        ]
        for spans in cases:
            with self.subTest(spans=spans), self.assertRaises(ValueError):
                Table(rows=rows, row_spans=spans)
        with self.assertRaises(ValueError):
            Draft(
                title="기안",
                body=[{"rows": rows, "row_spans": [{"row": 2, "col": 1, "span": 2}]}],
            )

    def test_table_layout_option_validation(self):
        for options in [
            {"col_aligns": ["center"]},
            {"col_aligns": ["center", "bottom"]},
            {"cell_padding_v": -1},
            {"cell_line_spacing_pct": 0},
        ]:
            with self.subTest(options=options), self.assertRaises(ValueError):
                Table(rows=[["항목", "내용"], ["1", "2"]], **options)

    def test_landscape_document_with_page_break_preserves_table_options(self):
        from hwpx.layout.pages import estimate_layout

        draft = Draft.model_validate_json(
            (BASE / "samples/attachment-landscape.json").read_bytes()
        )
        files, _ = make(draft)
        data = files["문서.hwpx"]
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            section = xml(z.read("Contents/section0.xml"))
            preview = z.read("Preview/PrvText.txt").decode()
        paper = section.find(".//{*}pagePr")
        self.assertEqual(
            [paper.get(name) for name in ["landscape", "width", "height"]],
            ["NARROWLY", "59528", "84186"],
        )
        margin = paper.find("./{*}margin")
        width = (
            int(paper.get("height"))
            - int(margin.get("left"))
            - int(margin.get("right"))
        )
        self.assertEqual(width, 72848)
        tables = section.findall(".//{*}tbl")
        for table in tables:
            self.assertEqual(int(table.find("./{*}sz").get("width")), width)
            header = table.find("./{*}tr")
            self.assertEqual(
                sum(int(n.get("width")) for n in header.findall(".//{*}cellSz")), width
            )
        self.assertEqual(
            tables[0].find('.//{*}cellSpan[@rowSpan="2"]').get("colSpan"), "1"
        )
        self.assertEqual(tables[0].find(".//{*}cellMargin").get("top"), "340")
        self.assertEqual(tables[0].find(".//{*}subList").get("vertAlign"), "CENTER")
        breaks = section.findall('./{*}p[@pageBreak="1"]')
        self.assertEqual(len(breaks), 1)
        self.assertIn("2. 요청 항목별 확인", "".join(breaks[0].itertext()))
        self.assertNotIn("<<<쪽나눔>>>", preview)
        layout = estimate_layout(data)
        self.assertEqual(layout.estimate.pages, 2)
        self.assertEqual(
            [{r.page for r in table.rows} for table in layout.tables], [{0}, {1}, {1}]
        )

    def test_page_margins_in_both_orientations(self):
        body = [{"rows": [["항목", "내용"], ["자료", "확인"]], "widths": [1, 2]}]
        margins_mm = {
            "top": 12.5,
            "bottom": 9.25,
            "left": 14.5,
            "right": 17,
            "header": 4.5,
            "footer": 0,
        }
        for orientation, flag, width in [
            ("portrait", "WIDELY", 50599),
            ("landscape", "NARROWLY", 75257),
        ]:
            with self.subTest(orientation=orientation):
                style = {
                    f"page_margin_{edge}_mm": mm for edge, mm in margins_mm.items()
                }
                draft = Draft(
                    kind="document",
                    title="쪽 여백",
                    body=body,
                    document_style={"orientation": orientation, **style},
                )
                data = make(draft)[0]["문서.hwpx"]
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    section = xml(z.read("Contents/section0.xml"))
                page = section.find(".//{*}pagePr")
                self.assertEqual(
                    (page.get("landscape"), page.get("width"), page.get("height")),
                    (flag, "59528", "84186"),
                )
                self.assertEqual(
                    dict(page.find("./{*}margin").attrib),
                    {
                        "top": "3543",
                        "bottom": "2622",
                        "left": "4110",
                        "right": "4819",
                        "header": "1276",
                        "footer": "0",
                        "gutter": "0",
                    },
                )
                table = section.find(".//{*}tbl")
                self.assertEqual(int(table.find("./{*}sz").get("width")), width)
                for row in table.findall("./{*}tr"):
                    self.assertEqual(
                        [
                            int(cell.get("width"))
                            for cell in row.findall("./{*}tc/{*}cellSz")
                        ],
                        [width // 3, width - width // 3],
                    )

    def test_page_margins_preserve_unspecified_values(self):
        expected = {
            "top": "4252",
            "bottom": "4252",
            "left": "5669",
            "right": "5669",
            "header": "2834",
            "footer": "2834",
            "gutter": "0",
        }
        for style, overrides, width in [
            (None, {}, "48190"),
            ({"orientation": "landscape"}, {}, "72848"),
            (
                {"page_margin_right_mm": 10, "page_margin_header_mm": None},
                {"right": "2835"},
                "51024",
            ),
        ]:
            with self.subTest(style=style):
                draft = Draft(
                    kind="document",
                    title="쪽 여백",
                    body="|항목|내용|\n|자료|확인|",
                    document_style=style,
                )
                data = make(draft)[0]["문서.hwpx"]
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    section = xml(z.read("Contents/section0.xml"))
                self.assertEqual(
                    dict(section.find(".//{*}pagePr/{*}margin").attrib),
                    {**expected, **overrides},
                )
                self.assertEqual(section.find(".//{*}tbl/{*}sz").get("width"), width)

    def test_page_margins_validate_available_space(self):
        for options, error in [
            ({"page_margin_left_mm": -1}, "page_margin_left_mm"),
            ({"page_margin_footer_mm": float("inf")}, "page_margin_footer_mm"),
            ({"page_margin_top_mm": 298}, "page_margin_top_mm"),
            ({"page_margin_left_mm": 190, "page_margin_right_mm": 25}, "본문 너비"),
            (
                {
                    "orientation": "landscape",
                    "page_margin_top_mm": 100,
                    "page_margin_bottom_mm": 100,
                },
                "본문 높이",
            ),
        ]:
            with (
                self.subTest(options=options),
                self.assertRaisesRegex(ValueError, error),
            ):
                DocumentStyle(**options)

        draft = Draft(
            kind="document",
            title="표 너비",
            body="|항목|내용|\n|자료|확인|",
            document_style={"page_margin_left_mm": 182, "page_margin_right_mm": 15},
        )
        self.assertIn("열의 너비", " ".join(review(draft)["errors"]))
        with self.assertRaisesRegex(ValueError, "열의 너비"):
            make(draft)

        wide = Draft.model_validate(
            {
                **draft.model_dump(),
                "document_style": {
                    **draft.document_style.model_dump(),
                    "orientation": "landscape",
                },
            }
        )
        self.assertFalse(review(wide)["errors"])
        self.assertIn("문서.hwpx", make(wide)[0])

    def test_page_break_text_body_and_direct_table(self):
        from hwpx.layout.pages import estimate_layout

        page_break = "<<<쪽나눔>>>"
        for has_unit in (False, True):
            with self.subTest(has_unit=has_unit):
                body = "첫 쪽\n" + page_break + "\n\n"
                if has_unit:
                    body += "(단위: 건)\n"
                body += "|항목|수량|\n|자료|1|"
                data = make(Draft(kind="document", title="쪽 나눔", body=body))[0][
                    "문서.hwpx"
                ]
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    section = xml(z.read("Contents/section0.xml"))
                self.assertEqual(
                    section.find(".//{*}pagePr").get("landscape"), "WIDELY"
                )
                self.assertEqual(section.find(".//{*}tbl/{*}sz").get("width"), "48190")
                marker = section.findall('./{*}p[@pageBreak="1"]')
                self.assertEqual(len(marker), 1)
                if has_unit:
                    self.assertIn("(단위: 건)", "".join(marker[0].itertext()))
                else:
                    self.assertIsNotNone(marker[0].find(".//{*}tbl"))
                self.assertNotIn(page_break, tx(data))
                layout = estimate_layout(data)
                self.assertEqual(layout.estimate.pages, 2)
                self.assertEqual({r.page for r in layout.tables[0].rows}, {1})

    def test_page_break_does_not_emit_empty_pages(self):
        for body in [
            "<<<쪽나눔>>>",
            "문단\n<<<쪽나눔>>>",
            "첫 문단\n<<<쪽나눔>>>\n\n<<<쪽나눔>>>\n다음 문단",
        ]:
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, "쪽 나눔"):
                make(Draft(kind="document", title="잘못된 쪽 나눔", body=body))

    def test_inline_table_review(self):
        d = Draft(
            kind="document",
            title="대조",
            body=[
                {
                    "rows": [
                        ["항목", "**금액**"],
                        ["내용", "**[color=#002244]100[/color]**"],
                        ["**합계**", "100"],
                    ],
                    "expected_totals": {"금액": 100},
                }
            ],
        )
        files, report = make(d)
        self.assertEqual(report["tables"][0]["status"], "일치")
        self.assertIn("100", tx(files["문서.hwpx"]))
        self.assertNotIn("[color=", tx(files["문서.hwpx"]))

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
        for item in r["items"]:
            prefix = f"제{item['number']}안_"
            report = json.loads(files[prefix + "검토.json"])
            self.assertEqual(report["groupware_fields"], item["groupware_fields"])
            self.assertEqual(report["groupware_fields"]["body"], prefix + "본문.hwpx")
            self.assertEqual(set(report["layout"]), {prefix + "본문.hwpx", prefix + "기안문.hwpx"})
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
