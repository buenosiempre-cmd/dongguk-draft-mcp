"""신규 기안과 본문 사본의 공통 작성 엔진. 파일 경로나 네트워크를 입력받지 않는다."""

from __future__ import annotations
import io, re, json, zipfile, datetime as dt
from pathlib import Path
from copy import deepcopy
from itertools import count
from xml.sax.saxutils import escape
from typing import Literal, Annotated
from blocks import (
    ATTACHMENT_REF,
    CellLineSpacing,
    CellPadding,
    HEADING,
    NUMBERED_ITEM,
    PAGE_BREAK,
    Table,
    parts,
    raw_text,
    audit_table,
    inline_runs,
    plain_inline,
    heading_attachment_suffix,
)
from lxml import etree as E
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from hwpx.oxml.section_format import PAGE_LANDSCAPE, PAGE_PORTRAIT
from hwpx.tools.package_validator import validate_editor_open_safety
from approval_review import RULES, check_approval, inspect_outputs, preview_html

SKELETON = json.loads(
    (Path(__file__).parent / "assets/skeleton.json").read_text("utf-8")
)


# Hancom stores the A4 edges in portrait order in both orientations.
_SECTION_PAGE = E.fromstring(
    (SKELETON["start"] + "<hp:p>" + SKELETON["sec"] + "</hp:p></hs:sec>").encode()
).find(".//{*}pagePr")
_A4_SHORT = int(_SECTION_PAGE.get("width"))
_A4_LONG = int(_SECTION_PAGE.get("height"))
_PAPER_SIZE = {"portrait": (_A4_SHORT, _A4_LONG), "landscape": (_A4_LONG, _A4_SHORT)}
_DEFAULT_PAGE_MARGINS = {
    edge: int(value) for edge, value in _SECTION_PAGE.find("./{*}margin").attrib.items()
}
_HWPUNIT_PER_MM = 7200 / 25.4
PageMarginMM = Annotated[float, Field(strict=True, ge=0, le=297)]


def _body_width(orientation, margins):
    return (
        _PAPER_SIZE[orientation][0]
        - margins["left"]
        - margins["right"]
        - margins["gutter"]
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


class DocumentStyle(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    orientation: Literal["portrait", "landscape"] = "portrait"
    page_margin_top_mm: PageMarginMM | None = None
    page_margin_bottom_mm: PageMarginMM | None = None
    page_margin_left_mm: PageMarginMM | None = None
    page_margin_right_mm: PageMarginMM | None = None
    page_margin_header_mm: PageMarginMM | None = None
    page_margin_footer_mm: PageMarginMM | None = None
    attachment_number: int | None = Field(default=None, strict=True, ge=1, le=999)
    subtitle: str = Field(default="", max_length=250)
    title_align: Literal["left", "center", "right"] = "center"
    title_size_pt: float = Field(default=17, ge=12, le=36)
    table_heading_gap_pt: float = Field(default=6, ge=0, le=24)
    cell_padding_v: CellPadding = 425
    cell_line_spacing_pct: CellLineSpacing = 140
    heading_space_before_pt: float = Field(default=8, ge=0, le=36)
    heading_space_after_pt: float = Field(default=3, ge=0, le=24)

    @field_validator("subtitle")
    @classmethod
    def single_line(cls, text):
        if any(c in text for c in "\r\n\t"):
            raise ValueError("부제는 한 줄로 작성하세요.")
        if text.startswith("(") and text.endswith(")"):
            return text[1:-1].strip()
        return text

    def page_margins(self) -> dict[str, int]:
        margins = _DEFAULT_PAGE_MARGINS.copy()
        for edge in ("top", "bottom", "left", "right", "header", "footer"):
            mm = getattr(self, f"page_margin_{edge}_mm")
            if mm is not None:
                margins[edge] = round(mm * _HWPUNIT_PER_MM)
        return margins

    @model_validator(mode="after")
    def page_has_body(self):
        margins = self.page_margins()
        if _body_width(self.orientation, margins) <= 0:
            raise ValueError("좌우 여백을 줄여 본문 너비를 확보하세요.")
        height = _PAPER_SIZE[self.orientation][1]
        if (
            sum(margins[edge] for edge in ("top", "bottom", "header", "footer"))
            >= height
        ):
            raise ValueError("상하·머리말·꼬리말 여백을 줄여 본문 높이를 확보하세요.")
        return self


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    title: str = Field(min_length=1, max_length=250)
    body: (
        Annotated[str, Field(min_length=1, max_length=30000)]
        | Annotated[list[str | Table], Field(min_length=1, max_length=1500)]
    )
    type: str = Field(default="", max_length=40)

    kind: Literal["approval", "document"] = "approval"
    document_style: DocumentStyle | None = None
    department: str = Field(default="동국대학교", max_length=60)
    recipient: str = Field(default="내부결재", max_length=160)
    via: str = Field(default="", max_length=140)
    attachments: list[str] = Field(default_factory=list, max_length=40)
    evidence: list[Evidence] = Field(default_factory=list, max_length=30)
    required: list[Literal["rules", "finance", "team", "input"]] = Field(
        default_factory=list, max_length=4
    )
    as_of: dt.date | None = None

    @model_validator(mode="after")
    def document_options_scope(self):
        if self.document_style is not None and self.kind != "document":
            raise ValueError('document_style은 kind="document"에만 적용합니다.')
        if (
            self.kind != "document"
            and isinstance(self.body, list)
            and any(isinstance(block, Table) and block.row_spans for block in self.body)
        ):
            raise ValueError('row_spans는 kind="document"에만 적용합니다.')
        return self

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
    subtitle = d.document_style.subtitle if d.document_style else ""
    t = "\n".join(
        [d.department, d.title, subtitle, body, d.recipient, d.via, *d.attachments]
    )
    guard(t)
    t = plain_inline(t)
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
        options = d.document_style or DocumentStyle()
        for part in parts(d, _body_width(options.orientation, options.page_margins())):
            if isinstance(part, Table):
                tables.append(audit_table(part, len(tables) + 1, errors, warn))
    except ValueError as e:
        errors.append(
            str(e) if type(e) is ValueError else "표의 행·열·단위 형식을 확인하세요."
        )
    if not d.title:
        errors.append("제목 미입력")
    if d.kind == "approval":
        check_approval(d, body, warn)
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
        for num in set(ATTACHMENT_REF.findall(body)):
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
    result = dict(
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
    if d.kind == "approval":
        result["form"] = "서울캠퍼스 기본양식함 · 통합기안문(한글기안기)"
        result["rules"] = RULES.copy()
    return result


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
    return "구조 검사·재열기 통과"


class RenderStyles:
    def __init__(self, header):
        self.root = E.fromstring(header.encode("utf-8"))
        self.paras = self.root.find(".//{*}paraProperties")
        self.chars = self.root.find(".//{*}charProperties")
        self.char_cache = {}
        self.para_cache = {}

    @staticmethod
    def add(group, node):
        # Style IDs are contiguous in the generator's skeleton.
        style_id = max(int(style.get("id")) for style in group) + 1
        node.set("id", str(style_id))
        group.append(node)
        group.set("itemCnt", str(len(group)))
        return style_id

    def paragraph(
        self,
        base,
        *,
        align=None,
        before=0,
        after=0,
        keep=False,
        line_spacing=None,
        keep_words=False,
    ):
        key = (base, align, before, after, keep, line_spacing, keep_words)
        if key in self.para_cache:
            return self.para_cache[key]
        node = deepcopy(self.paras.find(f'./{{*}}paraPr[@id="{base}"]'))
        if align is not None:
            node.find("./{*}align").set("horizontal", align.upper())
        breaking = node.find("./{*}breakSetting")
        if keep:
            breaking.set("keepWithNext", "1")
        if keep_words:
            breaking.set("breakLatinWord", "KEEP_WORD")
            # Hancom maps non-Latin BREAK_WORD to eojeol wrapping.
            # See rhwp issue #2185 for the import/export comparison.
            breaking.set("breakNonLatinWord", "BREAK_WORD")
        for name, amount in (("prev", before), ("next", after)):
            for space in node.findall(f".//{{*}}{name}"):
                space.set("value", str(round(amount * 100)))
        if line_spacing is not None:
            for spacing in node.findall(".//{*}lineSpacing"):
                spacing.set("value", str(line_spacing))
        style_id = self.add(self.paras, node)
        self.para_cache[key] = style_id
        return style_id

    def character(self, base, *, bold=False, color=None, size=None):
        if bold:
            base = {7: 8, 11: 12}.get(base, base)
        if color is None and size is None:
            return base
        key = (base, color, size)
        if key not in self.char_cache:
            node = deepcopy(self.chars.find(f'./{{*}}charPr[@id="{base}"]'))
            if color is not None:
                node.set("textColor", color)
            if size is not None:
                node.set("height", str(round(size * 100)))
            self.char_cache[key] = self.add(self.chars, node)
        return self.char_cache[key]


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
    styles = RenderStyles(files["Contents/header.xml"])
    document = d.kind == "document"
    options = d.document_style or DocumentStyle()
    margins = options.page_margins()
    table_width = _body_width(options.orientation, margins)
    section = s["sec"]
    if options.orientation == "landscape":
        section = section.replace(
            f'landscape="{PAGE_PORTRAIT}"', f'landscape="{PAGE_LANDSCAPE}"', 1
        )
    if margins != _DEFAULT_PAGE_MARGINS:
        attributes = " ".join(f'{edge}="{value}"' for edge, value in margins.items())
        section = re.sub(
            r"<hp:margin\b[^>]*/>", f"<hp:margin {attributes}/>", section, count=1
        )
    files["Contents/content.hpf"] = (
        files["Contents/content.hpf"]
        .replace(
            "__DATE__", dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        )
        .replace("__TITLE__", "기안 본문" if only else escape(plain_inline(d.title)))
    )

    def begin(style, page_break=False):
        i = next(uid)
        return (
            f'<hp:p id="{i}" paraPrIDRef="{style}" styleIDRef="0" pageBreak="{int(page_break)}" columnBreak="0" merged="0">'
            + (section if not i else "")
        )

    def para(t, style=20, c=7, *, page_break=False, normal_suffix=""):
        st = begin(style, page_break)
        for text, bold, color in list(inline_runs(t)) or [("", False, None)]:
            font = styles.character(c, bold=bold, color=color)
            st += f'<hp:run charPrIDRef="{font}"><hp:t>{escape(text)}</hp:t></hp:run>'
        if normal_suffix:
            st += (
                f'<hp:run charPrIDRef="7"><hp:t>{escape(normal_suffix)}</hp:t></hp:run>'
            )
        return st + "</hp:p>"

    def form_header():
        # 서울캠퍼스 통합기안문에서 측정한 항목명 칸과 행 높이. 본문은 쪽을 넘겨 흐르게 둔다.
        rows = [
            ("organ", "", d.department, 3701),
            ("recipient", "수신자", d.recipient, 2082),
            ("via", "(경유)", d.via, 1701),
            ("doctitle", "제  목", d.title, 2200),
        ]
        spec = (
            s["tbl"]
            .replace("__ID__", str(next(table_id)))
            .replace("__ROWS__", str(len(rows)))
            .replace("__COLS__", "2")
            .replace("__HEIGHT__", str(sum(row[3] for row in rows)))
            .replace('width="48000"', f'width="{table_width}"')
            .replace('borderFillIDRef="3"', 'borderFillIDRef="1"')
            .replace('repeatHeader="1"', 'repeatHeader="0"')
            .replace('pageBreak="CELL"', 'pageBreak="NONE"')
        )
        result = begin(20) + '<hp:run charPrIDRef="7">' + spec
        for index, (name, label, value, height) in enumerate(rows):
            result += "<hp:tr>"
            border = 5 if name == "doctitle" else 1
            if label:
                font = styles.character(8, size=12) if name == "doctitle" else 7
                cells = [
                    ("", 4714, para(label, 29)),
                    (name, table_width - 4714, para(value, 29, font)),
                ]
            else:
                cells = [("organ", table_width, para(value, 21, 9))]
            for col, (field, width, content) in enumerate(cells):
                result += (
                    f'<hp:tc name="{field}" header="0" hasMargin="1" protect="0" editable="0" dirty="0" borderFillIDRef="{border}">'
                    '<hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="CENTER" linkListIDRef="0" linkListNextIDRef="0" textWidth="0" textHeight="0" hasTextRef="0" hasNumRef="0">'
                    f'{content}</hp:subList><hp:cellAddr colAddr="{col}" rowAddr="{index}"/>'
                    f'<hp:cellSpan colSpan="{2 if name == "organ" else 1}" rowSpan="1"/>'
                    f'<hp:cellSz width="{width}" height="{height}"/>'
                    '<hp:cellMargin left="0" right="0" top="0" bottom="0"/></hp:tc>'
                )
            result += "</hp:tr>"
        return result + "</hp:tbl></hp:run></hp:p>" + para("", 20, 13)

    def table(rows, widths, part, gap_after=0, *, page_break=False):
        n = len(rows[0])
        total = plain_inline(rows[-1][0]).replace(" ", "") in ("합계", "총계")
        has_notes = not document and any(
            "※" in cell for row in part.rows[1:] for cell in row
        )
        padding = part.cell_padding_v
        if padding is None:
            padding = (
                options.cell_padding_v if document else (235 if has_notes else 141)
            )
        spacing = part.cell_line_spacing_pct
        if spacing is None:
            spacing = (
                options.cell_line_spacing_pct
                if document
                else (133 if has_notes else 140)
            )
        custom_padding = document or has_notes or part.cell_padding_v is not None
        spans = part.span_grid() if document else {}
        min_row_height = 2 * padding + 10 * spacing

        def min_cell_height(text):
            return min_row_height + 10 * spacing * text.count("\n")

        heights = [
            max(
                2100 if not document else min_row_height,
                max(
                    (
                        min_cell_height(text)
                        for col, text in enumerate(row)
                        if spans.get((i, col), 1) == 1
                    ),
                    default=min_row_height,
                ),
            )
            for i, row in enumerate(rows)
        ]
        for (row, col), span in spans.items():
            if span > 1:
                end = row + span
                shortfall = min_cell_height(rows[row][col]) - sum(heights[row:end])
                if shortfall > 0:
                    heights[end - 1] += shortfall
        spec = s["tbl"]
        if custom_padding:
            spec = spec.replace(
                'top="141" bottom="141"', f'top="{padding}" bottom="{padding}"'
            )
        if document or sum(heights) > _PAPER_SIZE[options.orientation][1] - sum(
            margins[side] for side in ("top", "bottom", "header", "footer")
        ):
            # Float with the anchor in the text flow, allowing rows and a repeated header.
            spec = spec.replace('treatAsChar="1"', 'treatAsChar="0"')
            if not part.split_rows:
                spec = spec.replace('pageBreak="CELL"', 'pageBreak="TABLE"')
            if gap_after:
                spec = spec.replace(
                    '<hp:outMargin left="0" right="0" top="0" bottom="0"',
                    f'<hp:outMargin left="0" right="0" top="0" bottom="{gap_after}"',
                )
        a = (
            begin(20, page_break)
            + '<hp:run charPrIDRef="7">'
            + spec.replace('width="48000"', f'width="{sum(widths)}"')
            .replace("__ID__", str(next(table_id)))
            .replace("__ROWS__", str(len(rows)))
            .replace("__COLS__", str(n))
            .replace("__HEIGHT__", str(sum(heights)))
        )
        for i, row in enumerate(rows):
            a += "<hp:tr>"
            for j, (x, width) in enumerate(zip(row, widths)):
                span = spans.get((i, j), 1)
                if span == 0:
                    continue
                height = sum(heights[i : i + span])
                emphasis = not i or (total and i == len(rows) - 1)
                visible = plain_inline(x)
                if i and re.fullmatch(r"[₩0-9,.% ()-]+", visible):
                    style = 28
                elif (document or has_notes) and i and not emphasis:
                    style = 29
                else:
                    style = 21
                if (
                    document
                    or has_notes
                    or part.col_aligns is not None
                    or part.cell_line_spacing_pct is not None
                ):
                    align = (
                        part.col_aligns[j]
                        if i and part.col_aligns is not None
                        else None
                    )
                    style = styles.paragraph(
                        style,
                        align=align,
                        line_spacing=spacing,
                        keep_words=document or has_notes,
                    )
                sub = "".join(
                    para(line, style, 12 if emphasis else 11) for line in x.split("\n")
                )
                vertical = part.cell_valign.upper()
                border = 4 if emphasis else 3
                a += (
                    f'<hp:tc name="" header="{int(i == 0)}" hasMargin="{int(custom_padding)}"'
                    f' protect="0" editable="0" dirty="0" borderFillIDRef="{border}">'
                    '<hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK"'
                    f' vertAlign="{vertical}" linkListIDRef="0" linkListNextIDRef="0"'
                    f' textWidth="0" textHeight="0" hasTextRef="0" hasNumRef="0">{sub}</hp:subList>'
                    f'<hp:cellAddr colAddr="{j}" rowAddr="{i}"/>'
                    f'<hp:cellSpan colSpan="1" rowSpan="{span}"/>'
                    f'<hp:cellSz width="{width}" height="{height}"/>'
                    f'<hp:cellMargin left="510" right="510" top="{padding}" bottom="{padding}"/></hp:tc>'
                )
            a += "</hp:tr>"
        return a + "</hp:tbl></hp:run></hp:p>"

    heading_style = (
        styles.paragraph(
            20,
            before=options.heading_space_before_pt,
            after=options.heading_space_after_pt,
            keep=True,
        )
        if document
        else 20
    )
    heading_char = styles.character(8, size=12) if document else 8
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
            xml += form_header()
        else:
            if options.attachment_number is not None:
                label = f"붙임 {options.attachment_number}"
                header.append(label)
                xml += para(label, styles.paragraph(20, after=3, keep=True), 12)
            header.append(d.title)
            subtitle = options.subtitle
            title_style = styles.paragraph(
                21, align=options.title_align, after=2 if subtitle else 5, keep=True
            )
            title_char = styles.character(9, size=options.title_size_pt)
            xml += para(d.title, title_style, title_char)
            if subtitle:
                header.append(f"({subtitle})")
                xml += para(header[-1], styles.paragraph(21, after=5, keep=True), 11)
    pieces = parts(d, table_width)
    lines = []
    page_break = False
    for index, part in enumerate(pieces):
        if document and isinstance(part, str) and part.strip() == PAGE_BREAK:
            page_break = True
            continue
        if page_break and part == "":
            continue
        if isinstance(part, Table):
            following = pieces[index + 1] if index + 1 < len(pieces) else None
            gap_after = (
                round(options.table_heading_gap_pt * 100)
                if document and isinstance(following, str) and HEADING.match(following)
                else 0
            )
            widths = part.sizes(table_width)
            rows = part.rows
            chunks = (
                [rows]
                if document
                else ([rows[0]] + rows[i : i + 15] for i in range(1, len(rows), 15))
            )
            for chunk in chunks:
                if part.unit:
                    label = f"(단위: {part.unit})"
                    xml += para(label, 28, 11, page_break=page_break)
                    lines.append(label)
                    page_break = False
                xml += table(chunk, widths, part, gap_after, page_break=page_break)
                page_break = False
                lines.extend("\t".join(row) for row in chunk)
        else:
            lines.append(part)
            style = 20
            v = part
            char = 7
            suffix = heading_attachment_suffix(part) if not document else None
            if suffix:
                v = part[: suffix.start()]
                if HEADING.match(v):
                    v = v.split(maxsplit=1)[1]
                style = 22 if NUMBERED_ITEM.match(plain_inline(v)) else heading_style
                char = 8
                lines[-1] = v + suffix[0]
            elif part.startswith("      ") and re.match(r"\d+\. ", part.strip()):
                style = 26
                v = part.lstrip()
            elif HEADING.match(part):
                v = part.split(maxsplit=1)[1]
                char = heading_char
                style = heading_style
                lines[-1] = v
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
            if not document and style == 22 and not suffix:
                # 짧은 항목 제목 뒤에 표나 하위 항목이 이어지는 등록 공문 형식.
                following = pieces[index + 1] if index + 1 < len(pieces) else None
                if (
                    isinstance(following, Table)
                    or (
                        isinstance(following, str)
                        and re.match(r"^\s*(?:[가-힣]\.\s+|\(단위[:：])", following)
                    )
                ) and not re.search(r"  |[.:：]\s*$", v[3:]):
                    char = 8
                    style = styles.paragraph(22, after=2, keep=True)
            xml += para(
                v,
                style,
                8 if style == 22 and d.type in ("원천세", "부가가치세") else char,
                page_break=page_break,
                normal_suffix=suffix[0] if suffix else "",
            )
            page_break = False
    files["Contents/section0.xml"] = xml + "</hs:sec>"
    files["Contents/header.xml"] = E.tostring(
        styles.root, encoding="UTF-8", xml_declaration=True, standalone=True
    )
    files["Preview/PrvText.txt"] = "\r\n".join(
        plain_inline(line) for line in header + lines
    )
    data = write_zip(files)
    check(data)
    return data


def reviewed_outputs(d, result, previews=None):
    outputs = {"기안문.hwpx" if d.kind == "approval" else "문서.hwpx": render(d)}
    if d.kind == "approval":
        outputs["본문.hwpx"] = render(d, True)
        images = {} if previews is not None else None
        inspect_outputs(d, outputs, result, images)
        if images:
            previews["조판검토.html"] = preview_html(d.title, result, images)
    return outputs


def review_draft(d):
    result = review(d)
    if d.kind == "approval" and not result["errors"]:
        reviewed_outputs(d, result)
    return result


def make(d, *, previews=None):
    result = review(d)
    if result["errors"]:
        raise ValueError(" / ".join(result["errors"]))
    outputs = reviewed_outputs(d, result, previews)
    outputs["검토.json"] = json.dumps(result, ensure_ascii=False, indent=2).encode()
    return outputs, result


def bundle(drafts: list[Draft], *, previews=None):
    """모든 안을 메모리에서 검토해 하나라도 오류가 있으면 파일을 쓰지 않는다."""
    if not 2 <= len(drafts) <= 10:
        raise ValueError("로컬 묶음은 2~10안으로 구성하세요.")
    if any(d.kind != "approval" for d in drafts):
        raise ValueError("일괄기안에는 기안문만 넣으세요.")
    files, items = {}, []
    for i, d in enumerate(drafts, 1):
        try:
            pages = {} if previews is not None else None
            docs, report = make(d, previews=pages)
        except ValueError as e:
            raise ValueError(f"제{i}안 검토 필요 — {e}") from e
        prefix = f"제{i}안_"
        report["groupware_fields"]["body"] = prefix + "본문.hwpx"
        report["layout"] = {prefix + name: info for name, info in report["layout"].items()}
        docs["검토.json"] = json.dumps(report, ensure_ascii=False, indent=2).encode()
        outputs = [prefix + name for name in docs]
        files.update(zip(outputs, docs.values()))
        if pages:
            previews.update({f"제{i}안_{name}": data for name, data in pages.items()})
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
                layout=report["layout"],
                groupware_fields=report["groupware_fields"],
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
