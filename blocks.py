"""문자열 원고와 dgu-hwpx 문단·표 원고를 같은 작성·검토 단위로 변환한다."""

import re
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

Cell = Annotated[str, Field(max_length=2000)]
Weight = Annotated[int, Field(strict=True, ge=1, le=1000)]


class Table(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    rows: list[list[Cell]] = Field(min_length=2, max_length=800)
    unit: str = Field(default="", max_length=60)
    widths: list[Weight] = Field(default_factory=list, max_length=16)
    expected_count: int | None = Field(default=None, ge=0, strict=True)
    expected_totals: dict[str, StrictInt] = Field(default_factory=dict, max_length=16)

    @model_validator(mode="after")
    def rectangular(self):
        n = len(self.rows[0])
        if not 2 <= n <= 16 or any(len(r) != n for r in self.rows):
            raise ValueError("표의 열 수를 2~16개로 맞추세요.")
        if self.widths and len(self.widths) != n:
            raise ValueError("열마다 너비 비율을 하나씩 지정하세요.")
        if any(self.rows[0].count(k) != 1 or not k for k in self.expected_totals):
            raise ValueError("합계 대조에는 중복되지 않는 머리글을 지정하세요.")
        if any(re.search(r"[\r\n\t]", x) for x in self.text()):
            raise ValueError("표의 각 셀과 단위는 한 줄로 지정하세요.")
        return self

    def text(self):
        if self.unit:
            yield f"(단위: {self.unit})"
        for row in self.rows:
            yield from row

    def sizes(self, width):
        weights = self.widths or [1] * len(self.rows[0])
        sizes = [width * w // sum(weights) for w in weights]
        sizes[-1] += width - sum(sizes)
        if min(sizes) < 2100:
            raise ValueError("가장 좁은 열의 너비 비율을 늘리세요.")
        return sizes


def parse_lines(lines):
    rows = []
    for raw in [*lines, None]:
        row = None
        if raw is not None:
            line = raw.strip()
            if line.startswith("|") and line.endswith("|") and line.count("|") >= 3:
                row = [v.strip() for v in line[1:-1].split("|")]
                if len(rows) == 1 and all(re.fullmatch(":?-{2,}:?", x) for x in row):
                    if len(row) != len(rows[0]):
                        raise ValueError("표 구분선과 머리글의 열 수가 다릅니다.")
                    continue
            elif "\t" in raw:
                row = [v.strip() for v in raw.split("\t")]
        if row is not None:
            rows.append(row)
        else:
            if rows:
                if len(rows) < 2:
                    raise ValueError("표는 머리글과 데이터 행이 필요합니다.")
                if any(len(r) != len(rows[0]) for r in rows):
                    raise ValueError("표의 열 수가 다릅니다.")
                yield Table(rows=rows)
                rows = []
            if raw is not None:
                yield raw.rstrip()


def raw_text(body):
    if isinstance(body, str):
        return body
    return "\n".join(x for b in body for x in ([b] if isinstance(b, str) else b.text()))


def parts(d):
    out, lines = [], []
    for b in [*([d.body] if isinstance(d.body, str) else d.body), None]:
        if isinstance(b, str):
            lines.extend(b.splitlines() or [""])
        else:
            out.extend(parse_lines(lines))
            lines = []
            if b is not None:
                out.append(b)
    while out and out[-1] == "":
        out.pop()
    if d.kind == "approval" and out and isinstance(out[-1], str):
        out[-1] = re.sub(r"(?:(?:^|\s+)끝\.)+$", "", out[-1]).rstrip()
        while out and out[-1] == "":
            out.pop()
    if not out:
        raise ValueError("본문을 입력하세요.")
    if sum(len(b.rows) * len(b.rows[0]) for b in out if isinstance(b, Table)) > 1600:
        raise ValueError("한 문서의 표는 1,600칸까지 지원합니다.")
    for i, b in enumerate(out):
        if not isinstance(b, Table):
            continue
        b.sizes(48190)
        if i and isinstance(out[i - 1], str):
            m = re.fullmatch(r"\s*\(단위\s*[:：]\s*([^()]+)\)\s*", out[i - 1])
            if m:
                if b.unit:
                    raise ValueError("표 단위는 한 곳에만 적으세요.")
                out[i] = Table(**{**b.model_dump(), "unit": m[1]})
                out[i - 1] = None
    out = [b for b in out if b is not None]
    for i, a in enumerate(d.attachments, 1):
        a = re.sub(r"^(?:붙임\s+)?(?:\d+[.)]\s+)?", "", a.strip()).rstrip(".")
        if not a or a.endswith("끝"):
            raise ValueError("붙임명과 수량만 입력하세요.")
        out.append(
            ("붙임  " if i == 1 else "      ")
            + (f"{i}. " if len(d.attachments) > 1 else "")
            + a
            + "."
        )
    if d.kind == "approval":
        if isinstance(out[-1], Table):
            table = out[-1]
            data = [v for r in table.rows[1:] for v in r]
            if "이하 빈칸" in data:
                if data.count("이하 빈칸") > 1 or any(
                    data[data.index("이하 빈칸") + 1 :]
                ):
                    raise ValueError("이하 빈칸 표시 뒤에 내용이 있습니다.")
            elif not data[-1]:
                if not any(data):
                    raise ValueError("마지막 표에 본문 내용이 없습니다.")
                index = max(i for i, v in enumerate(data) if v) + 1
                r, c = divmod(index, len(table.rows[0]))
                out[-1] = table.model_copy(deep=True)
                out[-1].rows[r + 1][c] = "이하 빈칸"
            else:
                out.append("  끝.")
        else:
            out[-1] += "  끝."
    return out


def audit_table(b, index, errors, warnings):
    header, *data = b.rows
    last = data.pop() if data[-1][0].replace(" ", "") in ("합계", "총계") else None
    prior_errors = len(errors)
    result = dict(
        table=index,
        rows=len(data),
        expected_count=b.expected_count,
        unit=b.unit,
        columns=[],
        checked=False,
    )
    if b.expected_count is not None:
        result["count_difference"] = len(data) - b.expected_count
        if result["count_difference"]:
            errors.append(
                f"표 {index} 상세행 수 차이 {result['count_difference']:+d}행"
            )
    subtotal = any(r[0].replace(" ", "") in ("소계", "합계", "총계") for r in data)
    for j, k in enumerate(header):
        expected = b.expected_totals.get(k)
        shown = last[j] if last and j else ""
        if expected is None and (not shown or shown == "이하 빈칸"):
            continue

        def number(x):
            if re.fullmatch(r"-?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)", x):
                return int(x.replace(",", ""))

        values = [number(r[j]) for r in data]
        actual = sum(values) if values and None not in values and not subtotal else None
        col = dict(
            column=k, calculated=actual, expected=expected, displayed=number(shown)
        )
        result["columns"].append(col)
        label = f"표 {index} {k}"
        if actual is None or (shown and number(shown) is None):
            (errors if expected is not None else warnings).append(
                label + " 합계 미확인. 소계·빈칸·정수 형식 확인"
            )
        if actual is not None:
            for key, name in [("expected", "입력 기준"), ("displayed", "표시 합계")]:
                if col[key] is not None:
                    diff = actual - col[key]
                    col[key + "_difference"] = diff
                    if diff:
                        errors.append(f"{label} {name}와 차이 {diff:+,}")
    result["checked"] = bool(result["columns"]) and all(
        c["calculated"] is not None
        and (c["expected"] is not None or c["displayed"] is not None)
        for c in result["columns"]
    )
    result["status"] = (
        "차이 또는 검증 오류"
        if len(errors) > prior_errors
        else "일치"
        if result["checked"]
        else "합계 미확인"
    )
    return result
