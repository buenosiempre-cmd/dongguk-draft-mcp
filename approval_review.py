"""동국대 통합기안문 작성 관행과 실제 출력의 조판 검사."""

import base64
from collections import Counter
from html import escape
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from hwpx.layout.lint import lint_layout
from hwpx.layout.pages import estimate_layout
from lxml import etree as E

from blocks import Table, plain_inline


RULES = {
    "name": "동국대학교 문서규정",
    "effective": "2026-09-23",
    "articles": [8, 13, 14, 15, 18],
    "source": "https://rule.dongguk.edu/lmxsrv/law/lawFullView.srv?SEQ=82&SEQ_HISTORY=3778",
    "checked": "2026-12-21",
}
# 제14조 항목 기호. 일반 문장이나 날짜는 항목으로 해석하지 않는다.
KOREAN = "가나다라마바사아자차카타파하거너더러머버서어저처커터퍼허"
ITEM = re.compile(
    rf"^(?:([0-9]{{1,3}})\.|([{KOREAN}])\.|([0-9]{{1,3}})\)|([{KOREAN}])\)|"
    rf"\(([0-9]{{1,3}})\)|\(([{KOREAN}])\)|([①-⑳])|([㉮-㉻]))(?=\s|$)"
)


def check_numbering(lines, warnings):
    counts = []
    for line in lines:
        marker = ITEM.match(line)
        if not marker:
            continue
        level = marker.lastindex - 1
        symbol = marker[level + 1]
        if level >= 6:
            number = ord(symbol) - ord("①" if level == 6 else "㉮") + 1
        elif level % 2:
            number = KOREAN.index(symbol) + 1
        else:
            number = int(symbol)
        if level > len(counts):
            warnings.append(
                f"제14조 항목 단계 확인 · {marker[0]} 앞의 상위 항목이 없습니다."
            )
            counts.extend([0] * (level - len(counts)))
        expected = counts[level] + 1 if level < len(counts) else 1
        if number != expected:
            warnings.append(
                f"제14조 항목 순서 확인 · {marker[0]}은 이 단계의 {expected}번째 자리입니다."
            )
        counts[level:] = [number]


def check_approval(draft, body, warnings):
    text = plain_inline(body)
    blocks = [draft.body] if isinstance(draft.body, str) else draft.body
    lines = [
        plain_inline(line).strip().lstrip("#").strip()
        for block in blocks
        if isinstance(block, str)
        for line in block.splitlines()
        if "\t" not in line and not line.strip().startswith("|")
    ]
    check_numbering(lines, warnings)
    if draft.recipient == "내부결재" and re.search(
        r"제출 협조 요청|자료 제출 요청", draft.title
    ):
        warnings.append(
            "수신자 확인 · 내부결재용 계획인지, 수신 부서에 보낼 요청문인지 구분하세요."
        )
    if re.search(
        r"(?m)^\s*(?:결재선|담당자 서명|발신명의|시행번호|공개구분)\s*[:：]", text
    ):
        warnings.append("결문과 결재 정보는 그룹웨어 시스템에서 확인하세요.")
    if re.search(r"(?m)^(?:.*\s)?끝\.\s*\n\s*\S", text) or (
        draft.attachments and text.rstrip().endswith("끝.")
    ):
        warnings.append(
            "제15조 끝 표시 확인 · 본문에 직접 적은 끝 표시와 붙임 말미를 대조하세요."
        )
    if re.search(r"(?m)^\s*\d{1,3}\.[가-힣]", text):
        warnings.append("항목 기호 뒤에 한 칸을 띄우세요.")
    if re.search(
        r"\d{4}\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일|\d{4}[-/]\d{1,2}[-/]\d{1,2}", text
    ):
        warnings.append(
            "제8조 날짜 표기 확인 · 연월일은 2026. 12. 21. 형식으로 작성하세요."
        )
    if re.search(r"\d{1,2}\s*시\s*\d{1,2}\s*분", text):
        warnings.append("제8조 시각 표기 확인 · 24시각제 14:30 형식을 사용하세요.")
    if any(re.search(r"(?<![금\d,])\d[\d,]*원(?!\s*\(금)", line) for line in lines):
        warnings.append("제8조 금액 확인 · 본문 금액에 한글 금액을 괄호로 병기하세요.")
    if re.search(r"제출.*요청|자료.*요청|조사.*협조", draft.title):
        if not re.search(r"기한|마감|까지|제출일", text):
            warnings.append("자료 요청 · 제출 기한을 확인하세요.")
        if not re.search(r"제출처|제출\s*방법|회신|그룹웨어|전자우편|공문|등록", text):
            warnings.append("자료 요청 · 제출 방법이나 회신 경로를 확인하세요.")
    if re.search(r"회신|자료 제출$", draft.title) and "관련" not in text:
        warnings.append("회신 · 요청 부서의 시행번호와 시행일을 확인하세요.")
    if re.search("정산|신고·납부", draft.title) and not re.search(
        "내역|금액|세액|집행액|합계", text
    ):
        warnings.append("정산·납부 · 대상 기간, 집계 내역과 합계 근거를 확인하세요.")
    for block in blocks:
        if isinstance(block, Table):
            for i, row in enumerate(block.rows[1:], 1):
                if sum(cell.count("※") for cell in row) > 1:
                    warnings.append(
                        f"요청사항 표 데이터 {i}행 · 보조설명을 한 줄로 줄이고 상세 기준은 붙임으로 옮기세요."
                    )
                    break
    if re.search(r"(?:처리\s*착오|실수)", text) and re.search(
        "환급|정정|정산", draft.title
    ):
        warnings.append(
            "조정 안내 · 확인된 조정 사유와 정산·환급 절차 중심으로 표현하세요."
        )


def render_pages(data):
    # GUI에서 띄운 MCP 프로세스에서도 현재 사용자의 로컬 설치를 찾는다.
    search = os.pathsep.join(
        [
            os.environ.get("PATH", ""),
            str(Path.home() / ".local/bin"),
            str(Path.home() / ".npm-global/bin"),
        ]
    )
    renderer = shutil.which("kordoc", path=search)
    if not renderer:
        raise FileNotFoundError("kordoc")
    with TemporaryDirectory(prefix="draft-layout-") as folder:
        path = Path(folder) / "proof.hwpx"
        path.write_bytes(data)
        subprocess.run(
            [renderer, "render", str(path), "--format", "svg", "-d", folder],
            env={**os.environ, "PATH": search},
            timeout=25,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        pages = sorted(
            path.parent.glob("page_*.svg"), key=lambda p: int(p.stem.split("_")[-1])
        )
        if not pages:
            raise ValueError("empty render")
        return [p.read_bytes() for p in pages]


def compact(text):
    return "".join(text.split())


def inspect_page(svg, number, issues):
    root = E.fromstring(
        svg, parser=E.XMLParser(resolve_entities=False, no_network=True)
    )
    _, _, width, height = map(float, root.get("viewBox").split())
    texts = [node for node in root.findall(".//{*}text") if (node.text or "").strip()]
    if not texts:
        issues.append(f"{number}쪽 · 빈 쪽을 확인하세요.")
    for group in root.findall('.//{*}g[@data-kordoc-type="paragraph"]'):
        runs = group.findall("./{*}text")
        if runs and (runs[0].text or "").strip().startswith("※"):
            if len({r.get("y") for r in runs}) > 1:
                issues.append(
                    f"{number}쪽 · 표의 보조설명이 여러 줄입니다. 핵심 조건을 한 줄로 줄이세요."
                )
    borders = [
        (float(line.get("y1")), max(float(line.get("x1")), float(line.get("x2"))))
        for line in root.findall(".//{*}line")
        if line.get("y1") == line.get("y2")
    ]
    runs_by_line = {}
    for node in texts:
        x, y = float(node.get("x")), float(node.get("y"))
        right = x + float(node.get("textLength", "0"))
        runs_by_line.setdefault(round(y, 1), []).append((x, right))
        if min(x, y) < -0.5 or right > width + 0.5 or y > height + 0.5:
            issues.append(
                f"{number}쪽 · 용지 밖으로 나간 글자가 있습니다. 표 폭과 문단 배치를 확인하세요."
            )
        if re.search("[가-힣]", node.text) and "Malgun Gothic" not in node.get(
            "font-family", ""
        ):
            issues.append(f"{number}쪽 · 맑은 고딕 지정 여부를 확인하세요.")
        if node.text.startswith("(단위:"):
            edges = [(h, end) for h, end in borders if 0 < h - y < 24]
            if not edges:
                issues.append(f"{number}쪽 · 단위와 표가 같은 쪽에 있는지 확인하세요.")
            else:
                top = min(h for h, _ in edges)
                if abs(max(end for h, end in edges if h == top) - right) > 0.5:
                    issues.append(f"{number}쪽 · 단위가 표 오른쪽 끝과 어긋납니다.")
    for runs in runs_by_line.values():
        runs.sort()
        if any(end > start + 1 for (_, end), (start, _) in zip(runs, runs[1:])):
            issues.append(
                f"{number}쪽 · 같은 줄 글자가 겹칠 수 있습니다. 칸 너비와 자간을 확인하세요."
            )
            break
    visible = compact("".join(node.text for node in texts))
    if number > 1 and visible in ("끝.", "끝"):
        issues.append(f"{number}쪽 · 끝 표시만 넘어갔습니다. 앞쪽의 간격을 줄이세요.")
    return visible


def inspect_file(data, images, name, expected_fields):
    issues = []
    result = {"structure": "통과", "issues": issues, "pages": None, "status": "미검증"}
    with ZipFile(io.BytesIO(data)) as archive:
        expected = compact(archive.read("Preview/PrvText.txt").decode())
        section = E.fromstring(archive.read("Contents/section0.xml"))
    fields = {
        c.get("name"): "".join(c.itertext())
        for c in section.findall(".//{*}tc")
        if c.get("name")
    }
    if fields != expected_fields:
        raise ValueError("통합기안문 제목·수신자·경유·기관명과 본문 분리를 확인하세요.")
    written = compact("".join(section.itertext()))
    if written != expected:
        issues.append(
            "HWPX 본문과 텍스트 미리보기가 다릅니다. 항목 순서와 누락을 확인하세요."
        )
    if not written.endswith(("끝.", "이하빈칸")):
        issues.append("제15조 끝 표시 위치를 확인하세요.")
    try:
        for finding in lint_layout(data).findings:
            detail = finding.detail or {}
            if detail.get("kind") in ("horizontal", "vertical"):
                issues.append(
                    f"표 셀 {detail.get('addr', '')} · 글자 넘침 위험. 열 너비와 줄 수를 확인하세요."
                )
            else:
                issues.append(f"표 구조·쪽 경계 확인 · {finding.code}")
        result["estimated_pages"] = estimate_layout(data).estimate.pages
    except (
        ValueError,
        TypeError,
        RuntimeError,
        OSError,
        KeyError,
        IndexError,
        AttributeError,
    ) as error:
        issues.append(f"표와 쪽 배치 분석 일부 미완료 · {type(error).__name__}")
    try:
        pages = render_pages(data)
        page_text = [inspect_page(page, i, issues) for i, page in enumerate(pages, 1)]
        rendered = "".join(page_text)
    except (
        OSError,
        subprocess.SubprocessError,
        E.XMLSyntaxError,
        ValueError,
        TypeError,
    ) as error:
        issues.append(
            f"Kordoc 렌더 미완료 · {type(error).__name__}. 한글에서 모든 쪽을 확인하세요."
        )
        return result
    if images is not None:
        images[name] = pages
    if len(pages) > 1:
        if expected_fields and page_text[0].endswith(
            compact(expected_fields["doctitle"])
        ):
            issues.append(
                "첫 쪽에 두문과 제목만 표시됩니다. 첫 표를 나누거나 표 높이를 줄이세요."
            )
        headings = [
            compact("".join(p.itertext()))
            for p in section.findall("./{*}p")
            if p.find("./{*}run/{*}tbl") is None
            and p.find('./{*}run[@charPrIDRef="8"]') is not None
        ]
        for i, page in enumerate(page_text[:-1], 1):
            if any(title and page.endswith(title) for title in headings):
                issues.append(f"{i}쪽 · 항목 제목과 다음 문단이 갈라졌는지 확인하세요.")
    missing = Counter(expected) - Counter(rendered)
    if missing:
        issues.append(
            f"렌더에서 원고 문자 {missing.total()}개가 부족합니다. 누락·잘림을 확인하세요."
        )
    if result.get("estimated_pages", len(pages)) != len(pages):
        issues.append("조판 도구 간 쪽수가 다릅니다. 한글에서 쪽 경계를 확인하세요.")
    result.update(
        status="확인 필요" if issues else "자동 검사 통과",
        pages=len(pages),
        issues=list(dict.fromkeys(issues)),
    )
    return result


def inspect_outputs(draft, outputs, result, images):
    fields = {
        "organ": plain_inline(draft.department),
        "recipient": plain_inline(draft.recipient),
        "via": plain_inline(draft.via),
        "doctitle": plain_inline(draft.title),
    }
    result["groupware_fields"] = {**fields, "body": "본문.hwpx"}
    result["layout"] = {
        name: inspect_file(data, images, name, fields if name == "기안문.hwpx" else {})
        for name, data in outputs.items()
    }
    for name, report in result["layout"].items():
        result["warnings"].extend(f"{name} · {message}" for message in report["issues"])
    result["manual_checks"] = [
        "전용 양식 해당 여부, 수신처와 결재선, 붙임 실물 및 인용 근거 확인",
        "웹한글에서 끼워 넣은 뒤 쪽 경계·결문 확인",
    ]
    if result["unresolved"] or result["warnings"]:
        result["state"] = "확인 필요"


def preview_html(title, report, images):
    findings = [*report["unresolved"], *report["warnings"], *report["manual_checks"]]
    notes = "".join(f"<li>{escape(item)}</li>" for item in findings)
    sections = []
    for name, pages in images.items():
        status = escape(report["layout"][name]["status"])
        sections.append(f"<h2>{escape(name)} · {len(pages)}쪽 · {status}</h2>")
        for i, page in enumerate(pages, 1):
            encoded = base64.b64encode(page).decode()
            sections.append(
                f'<img alt="{escape(name)} {i}쪽" src="data:image/svg+xml;base64,{encoded}">'
            )
    return f"""<!doctype html><html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'">
<title>{escape(title)} · 조판 검토</title>
<style>body{{margin:24px auto;padding:0 16px;max-width:850px;background:#eff2f4;color:#1c2f42;font:16px/1.6 sans-serif;word-break:keep-all}}
article,img{{box-shadow:0 1px 5px #17344d20;background:white}}article{{padding:20px 28px;border-top:4px solid #24565d}}
h1{{font-size:1.35rem;margin:0}}h2{{font-size:1.05rem;margin-top:28px}}img{{display:block;width:100%;margin:0 0 20px}}
ul{{padding-left:22px}}@media print{{article,img{{break-after:page;box-shadow:none}}h2{{display:none}}body{{margin:0;padding:0}}}}</style>
<article><h1>{escape(title)}</h1><p>서울캠퍼스 통합기안문 · {escape(report["state"])}</p>
<ul>{notes}</ul><small>문서규정 제8·13·14·15·18조 · 2026. 9. 23. 시행 · Kordoc 미리보기</small></article>
{"".join(sections)}</html>""".encode()
