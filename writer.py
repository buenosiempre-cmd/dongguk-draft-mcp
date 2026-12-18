"""신규 기안과 본문 사본의 공통 작성 엔진. 파일 경로나 네트워크를 입력받지 않는다."""

from __future__ import annotations
import io, re, json, zipfile, datetime as dt
from pathlib import Path
from itertools import count
from xml.sax.saxutils import escape
from typing import Literal, Annotated
from blocks import Table, parts, raw_text, audit_table
from pydantic import BaseModel, ConfigDict, Field, field_validator
from hwpx.tools.package_validator import validate_editor_open_safety

SKELETON = json.loads(
    (Path(__file__).parent / "assets/skeleton.json").read_text("utf-8")
)


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal["rules", "finance", "team", "input"]
    ref: str = Field(min_length=1, max_length=240)
    locator: str = Field(min_length=1, max_length=360)
    date: dt.date | None = None
    claim: str = Field(min_length=1, max_length=500)
    topic: str = Field(default="", max_length=100)
    conflict: bool = False


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    title: str = Field(min_length=1, max_length=250)
    body: (
        Annotated[str, Field(min_length=1, max_length=30000)]
        | Annotated[list[str | Table], Field(min_length=1, max_length=1500)]
    )
    type: str = Field(default="", max_length=40)

    kind: Literal["approval", "document"] = "approval"
    department: str = Field(default="동국대학교", max_length=60)
    recipient: str = Field(default="내부결재", max_length=160)
    via: str = Field(default="", max_length=140)
    attachments: list[str] = Field(default_factory=list, max_length=40)
    evidence: list[Evidence] = Field(default_factory=list, max_length=30)
    required: list[Literal["rules", "finance", "team", "input"]] = Field(
        default_factory=list, max_length=4
    )
    as_of: dt.date | None = None

    @field_validator("body")
    @classmethod
    def length(cls, v):
        text = raw_text(v)
        if not text.strip() or len(text) > 30000:
            raise ValueError("본문은 1~30,000자로 입력하세요.")
        return v

    @field_validator("attachments")
    @classmethod
    def names(cls, v):
        if any(not x.strip() or len(x) > 200 or "\n" in x or "\r" in x for x in v):
            raise ValueError("붙임 이름과 수량을 한 항목씩 입력하세요.")
        return [x.strip() for x in v]

    @field_validator("title", "via", "recipient", "department")
    @classmethod
    def single(cls, v):
        if "\n" in v or "\r" in v:
            raise ValueError("한 줄로 작성하세요.")
        return v.strip()


def money(n: int):
    if type(n) is not int or not 0 <= n < 10**16:
        raise ValueError("금액은 0 이상 1경 미만의 정수입니다.")
    digit = "영일이삼사오육칠팔구"
    parts = []
    for i, group in enumerate(["", "만", "억", "조"]):
        q = n // (10000**i) % 10000
        if q:
            words = "".join(
                digit[q // 10**j % 10] + ["", "십", "백", "천"][j]
                for j in range(3, -1, -1)
                if q // 10**j % 10
            )
            parts.insert(0, words + group)
    return f"금{n:,}원(금{''.join(parts) or '영'}원)"


def guard(t):
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]|[\ufffe\uffff]", t):
        raise ValueError("제어 문자를 제거해 주세요.")
    if re.search(
        r"(?<!\d)\d{6}[- ]?[1-8]\d{6}(?!\d)|(?:계좌|입금번호|비밀[ ]?번호|[Pp][Ww])[^\n]{0,10}\d[\d -]{3,}",
        t,
    ):
        raise ValueError(
            "개인 식별번호, 계좌번호 또는 비밀번호로 보이는 값이 있어 생성하지 않았습니다. 마스킹하세요."
        )


def review(d):
    raw = d.model_dump_json()
    guard(raw)
    body = raw_text(d.body)
    t = "\n".join([d.department, d.title, body, d.recipient, d.via, *d.attachments])
    guard(t)
    todo = sorted(
        set(
            re.findall(
                r"\[[^\]\n]{1,100}\]|\{\{[^}\n]+\}\}|○{2,}|미확인|미정|미확정|확인 필요",
                t,
            )
        )
    )
    todo = [v for v in todo if not re.fullmatch(r"\[붙임\s*\d+\]", v)]
    warn = []
    errors = []
    tables = []
    try:
        for part in parts(d):
            if isinstance(part, Table):
                tables.append(audit_table(part, len(tables) + 1, errors, warn))
    except ValueError as e:
        errors.append(
            str(e) if type(e) is ValueError else "표의 행·열·단위 형식을 확인하세요."
        )
    if not d.title:
        errors.append("제목 미입력")
    if d.kind == "approval":
        if not d.department:
            warn.append("기관명 미입력")
        if d.recipient == "수신자 참조":
            warn.append(
                "수신자 목록을 그룹웨어 수신처와 대조하세요. 공람자·협조자와 구분하세요."
            )
        if body.strip().splitlines()[0].strip("#* ") == d.title:
            errors.append("본문 첫 줄의 제목을 분리하세요.")
        if "붙임" in body and not d.attachments:
            warn.append("본문에서 붙임을 언급했으나 붙임 목록이 없습니다.")
        for num in set(re.findall(r"\[붙임\s*([0-9]{1,4})\]", body)):
            if not 1 <= int(num) <= len(d.attachments):
                errors.append(
                    f"[붙임{num}] 참조와 붙임 목록 {len(d.attachments)}개가 맞지 않습니다."
                )
        if d.as_of:
            years = sorted(
                set(re.findall(r"(?<!\d)(20\d{2})(?=년|\.\s*\d{1,2}\.)", body))
            )
            other = [year for year in years if int(year) != d.as_of.year]
            if other:
                warn.append(
                    "기준연도와 다른 연도 확인(관련 문서·전년도 포함) "
                    + ", ".join(other)
                )
        if len(set(d.attachments)) < len(d.attachments):
            warn.append("같은 붙임 항목이 반복됩니다.")
        if re.search(r"(?m)^\s*(?:결재선|전결권자|공개구분|시행번호)\s*[:：]", body):
            errors.append("결재선·전결·시행 정보는 본문에서 분리하세요.")
    if d.kind == "approval" and not d.recipient:
        warn.append("수신자 미입력")
    if d.kind == "approval" and re.search(
        r"(?m)^\s*(?:붙임(?:\s|[：:])|수신자\s|제\s*목\s*[：:])", body
    ):
        errors.append("본문에서 붙임 목록·수신자·제목을 분리하세요.")
    for a in d.attachments:
        if not re.search(r"(?:\d+|\[.*?\])\s*(부|매|건|식|개|권)\s*\.?$", a):
            warn.append("붙임 수량을 확인하세요.")
    if d.attachments:
        warn.append("표시 목록만 생성됩니다. 실제 파일명·개수·권한은 별도 대조하세요.")
    for m in re.finditer(
        r"(?<!\d)(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.(?:\s*\(([월화수목금토일])\))?", t
    ):
        try:
            day = dt.date(*map(int, m.groups()[:3]))
            if m[4] and m[4] != "월화수목금토일"[day.weekday()]:
                errors.append("요일 불일치 " + m[0])
        except ValueError:
            errors.append("날짜 오류 " + m[0])
    for m in re.finditer(r"(?<![\d:])(\d{1,2}):(\d{2})(?![\d:])", t):
        if int(m[1]) > 23 or int(m[2]) > 59:
            errors.append("시각 오류 " + m[0])
    for m in re.finditer(r"금\s*([\d,]+)원(?:\s*\(금([가-힣]+)원\))?", t):
        digits = m[1].replace(",", "")
        if not digits or len(digits) > 16:
            errors.append("금액 범위 또는 형식 오류")
            continue
        expected = money(int(digits))
        if not m[2]:
            warn.append("한글 금액 병기 확인 " + expected)
        elif expected != m[0].replace(" ", ""):
            errors.append("숫자·한글 금액 또는 쉼표 불일치 " + expected)
    sources = {e.source for e in d.evidence}
    topics = {}
    for e in d.evidence:
        if e.topic:
            topics.setdefault(e.topic, set()).add(e.claim.strip())
        if e.conflict:
            warn.append("근거 충돌 표시 " + e.ref)
        if not e.date:
            warn.append("기준일 누락 " + e.ref)
        elif d.as_of and e.date > d.as_of:
            warn.append("문서 기준일 이후 자료 " + e.ref)
    for k, claims in topics.items():
        if len(claims) > 1:
            warn.append("같은 항목의 설명이 다릅니다. 대조 필요 " + k)
    for k in sorted(set(d.required) - sources):
        warn.append("필요한 근거 누락 " + k)
    if "team" in sources and not {"rules", "finance"} & sources:
        warn.append("팀 사례만으로 규정·회계 근거를 확정하지 마세요.")
    if re.search("제[0-9]+조", t) or "rules" in sources:
        warn.append(
            "규정 인용의 실존·적용 시점·해당 업무 적용 여부를 별도로 확인하세요."
        )
    if not sources:
        warn.append("근거 미첨부")
    return dict(
        state="입력 수정" if errors else "검토용 초안",
        errors=errors,
        unresolved=todo,
        tables=tables,
        attachment_count=len(d.attachments),
        warnings=list(dict.fromkeys(warn)),
        sources=[e.model_dump(mode="json") for e in d.evidence],
        as_of=d.as_of.isoformat() if d.as_of else None,
        verified=False,
    )


def write_zip(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in files.items():
            z.writestr(
                name,
                data,
                compress_type=zipfile.ZIP_STORED
                if name == "mimetype"
                else zipfile.ZIP_DEFLATED,
            )
    return out.getvalue()


def check(data):
    report = validate_editor_open_safety(data)
    if (
        not report.reopen_ok
        or report.blocking_package_errors
        or report.document_validation_error
        or report.validate_document.issues
        or report.validate_package.issues
    ):
        raise ValueError("HWPX 구조 검사 실패. 표·문단·호환 항목을 점검하세요.")
    return "구조 검사·재열기 통과. 화면·쪽 나눔은 별도 확인"


def render(d, only=False):
    s = SKELETON
    files = s["files"].copy()
    uid = count()
    table_id = count(11000)
    files["Contents/header.xml"] = (
        files["Contents/header.xml"]
        .replace("__FONT__", "맑은 고딕")
        .replace("__PT__", "1100")
        .replace("__LINE__", "160")
    )
    # 11pt 맑은 고딕의 "붙임  " 폭에 후속 번호를 맞춘다.
    files["Contents/header.xml"] = re.sub(
        r'<hh:paraPr id="26".*?</hh:paraPr>',
        lambda m: (
            m[0]
            .replace('left value="3600"', 'left value="3296"')
            .replace('left value="7200"', 'left value="6592"')
        ),
        files["Contents/header.xml"],
        flags=re.S,
    )
    files["Contents/content.hpf"] = (
        files["Contents/content.hpf"]
        .replace(
            "__DATE__", dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        )
        .replace("__TITLE__", "기안 본문" if only else escape(d.title))
    )

    def begin(style):
        i = next(uid)
        return (
            f'<hp:p id="{i}" paraPrIDRef="{style}" styleIDRef="0" pageBreak="0" columnBreak="0" merged="0">'
            + (s["sec"] if not i else "")
        )

    def para(t, style=20, c=7):
        st = begin(style)
        for x in re.split(r"(\*\*[^*]+\*\*)", t):
            if t and not x:
                continue
            bold = x.startswith("**") and len(x) > 4 and x.endswith("**")
            font = c + 1 if bold and c in (7, 11) else c
            val = escape(x[2:-2] if bold else x)
            st += f'<hp:run charPrIDRef="{font}"><hp:t>{val}</hp:t></hp:run>'
        return st + "</hp:p>"

    def table(rows, widths):
        n = len(rows[0])
        total = rows[-1][0].replace(" ", "") in ("합계", "총계")
        a = (
            begin(20)
            + '<hp:run charPrIDRef="7">'
            + s["tbl"]
            .replace('width="48000"', f'width="{sum(widths)}"')
            .replace("__ID__", str(next(table_id)))
            .replace("__ROWS__", str(len(rows)))
            .replace("__COLS__", str(n))
            .replace("__HEIGHT__", str(len(rows) * 2100))
        )
        for i, row in enumerate(rows):
            a += "<hp:tr>"
            for j, x in enumerate(row):
                width = widths[j]
                emphasis = not i or (total and i == len(rows) - 1)
                sub = para(
                    x,
                    28 if i and re.fullmatch(r"[₩0-9,.% ()-]+", x) else 21,
                    12 if emphasis else 11,
                )
                a += f'<hp:tc name="" header="{int(i == 0)}" hasMargin="0" protect="0" editable="0" dirty="0" borderFillIDRef="{4 if emphasis else 3}"><hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="CENTER" linkListIDRef="0" linkListNextIDRef="0" textWidth="0" textHeight="0" hasTextRef="0" hasNumRef="0">{sub}</hp:subList><hp:cellAddr colAddr="{j}" rowAddr="{i}"/><hp:cellSpan colSpan="1" rowSpan="1"/><hp:cellSz width="{width}" height="2100"/><hp:cellMargin left="510" right="510" top="141" bottom="141"/></hp:tc>'
            a += "</hp:tr>"
        return a + "</hp:tbl></hp:run></hp:p>"

    header = []
    xml = s["start"]
    if not only:
        if d.kind == "approval":
            header = [
                d.department,
                "수신자      " + d.recipient,
                "(경유)      " + d.via,
                "제  목      " + d.title,
            ]
            xml += (
                para(header[0], 21, 9)
                + para("")
                + para(header[1])
                + para(header[2])
                + para(header[3], 27)
                + para("", 20, 13)
            )
        else:
            header = [d.title]
            xml += para(d.title, 21, 9) + para("")
    pieces = parts(d)
    lines = []
    for part in pieces:
        if isinstance(part, Table):
            widths = part.sizes(48190)
            rows = part.rows
            for i in range(1, len(rows), 15):
                if part.unit:
                    label = f"(단위: {part.unit})"
                    xml += para(label, 28, 11)
                    lines.append(label)
                chunk = [rows[0]] + rows[i : i + 15]
                xml += table(chunk, widths)
                lines.extend("\t".join(row) for row in chunk)
        else:
            lines.append(part)
            style = 20
            v = part
            if part.startswith("      ") and re.match(r"\d+\. ", part.strip()):
                style = 26
                v = part.lstrip()
            elif re.match(r"^#{1,5}\s+\S", part):
                v = "**" + part.split(maxsplit=1)[1] + "**"
            else:
                for pat, pid in zip(
                    [
                        r"\d+\.",
                        r"[가-힣]\.",
                        r"\d+\)",
                        r"[가-힣]\)",
                        r"\(\d+\)",
                        r"\([가-힣]\)",
                        r"[①-⑳]",
                        r"[㉮-㉻]",
                    ],
                    [22, 23, 24, 25, 30, 31, 32, 33],
                ):
                    if re.match(pat + r"\s+", part.strip()):
                        style = pid
                        v = part.strip()
                        break
            xml += para(
                v, style, 8 if style == 22 and d.type in ("원천세", "부가가치세") else 7
            )
    files["Contents/section0.xml"] = xml + "</hs:sec>"
    files["Preview/PrvText.txt"] = "\r\n".join(header + lines).replace("**", "")
    data = write_zip(files)
    check(data)
    return data


def make(d):
    result = review(d)
    if result["errors"]:
        raise ValueError(" / ".join(result["errors"]))
    outputs = {"기안문.hwpx" if d.kind == "approval" else "문서.hwpx": render(d)}
    if d.kind == "approval":
        outputs["본문.hwpx"] = render(d, True)
    outputs["검토.json"] = json.dumps(result, ensure_ascii=False, indent=2).encode()
    return outputs, result


def bundle(drafts: list[Draft]):
    """모든 안을 메모리에서 검토해 하나라도 오류가 있으면 파일을 쓰지 않는다."""
    if not 2 <= len(drafts) <= 10:
        raise ValueError("로컬 묶음은 2~10안으로 구성하세요.")
    if any(d.kind != "approval" for d in drafts):
        raise ValueError("일괄기안에는 기안문만 넣으세요.")
    files, items = {}, []
    for i, d in enumerate(drafts, 1):
        try:
            docs, report = make(d)
        except ValueError as e:
            raise ValueError(f"제{i}안 검토 필요 — {e}") from e
        outputs = [f"제{i}안_{name}" for name in docs]
        files.update(zip(outputs, docs.values()))
        items.append(
            dict(
                number=i,
                title=d.title,
                recipient=d.recipient,
                via=d.via,
                attachments=d.attachments,
                files=outputs,
                unresolved=report["unresolved"],
                warnings=report["warnings"],
            )
        )
    summary = dict(
        items=items,
        action_executed=False,
        approval_authority=None,
        checks=[
            "안 사이의 관련성과 같은 양식 사용 여부 확인",
            "안별 수신처·붙임·시행 여부 확인",
            "결재선과 전결 근거 별도 확인",
        ],
        verified=False,
    )
    files["묶음검토.json"] = json.dumps(summary, ensure_ascii=False, indent=2).encode()
    return files, summary
