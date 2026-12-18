"""로컬 전용. input 안에 둔 HWPX의 지정 문자열 교체 또는 단일 body 셀 분리."""

import io, os, re, zipfile, copy
from pathlib import Path
from lxml import etree as E
from writer import guard, check, write_zip


def home():
    return (
        Path(os.environ.get("DGD_HOME", Path.home() / "DonggukDrafts"))
        .expanduser()
        .resolve()
    )


def read_input(name):
    if not re.fullmatch(r"[^/\\:\x00-\x1f]{1,200}\.hwpx", name, re.I):
        raise ValueError("input 폴더 바로 아래의 .hwpx 파일명만 입력하세요.")
    folder = home() / "input"
    p = folder / name
    if (
        folder.is_symlink()
        or p.is_symlink()
        or not p.is_file()
        or p.stat().st_size > 16000000
    ):
        raise ValueError("파일 위치·크기(16MB)·링크 여부를 확인하세요.")
    with zipfile.ZipFile(p) as z:
        if (
            len(z.filelist) > 256
            or sum(i.file_size for i in z.filelist) > 32000000
            or len(set(z.namelist())) != len(z.filelist)
        ):
            raise ValueError("HWPX 압축 범위 초과 또는 중복 파일")
        data = {}
        for f in z.filelist:
            if (
                f.filename.startswith("/")
                or "\\" in f.filename
                or ".." in f.filename.split("/")
                or f.flag_bits & 1
            ):
                raise ValueError("지원하지 않는 HWPX입니다.")
            if f.is_dir():
                continue
            if f.filename not in (
                "mimetype",
                "version.xml",
                "Contents/header.xml",
                "settings.xml",
                "Contents/content.hpf",
                "META-INF/container.xml",
                "META-INF/container.rdf",
                "META-INF/manifest.xml",
                "Preview/PrvText.txt",
                "Preview/PrvImage.png",
            ) and not re.fullmatch(
                r"Contents/section\d+\.xml|BinData/[\w.-]+\.(?:png|jpe?g|gif|bmp)",
                f.filename,
                re.I,
            ):
                raise ValueError(
                    "스크립트·개체·서명 등 미지원 항목이 있어 중단했습니다."
                )
            v = z.read(f)
            if f.filename.endswith((".xml", ".rdf", ".hpf")) and (
                b"<!DOCTYPE" in v.upper() or b"<!ENTITY" in v.upper() or b"\x00" in v
            ):
                raise ValueError("지원하지 않는 XML입니다.")
            data[f.filename] = v
    sections = sorted(f for f in data if re.fullmatch(r"Contents/section\d+.xml", f))
    if not sections or data.get("mimetype") != b"application/hwp+zip":
        raise ValueError("HWPX 형식을 확인하세요.")
    return data, sections


def xml(b):
    return E.fromstring(
        b, parser=E.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    )


def encode(x):
    return E.tostring(x, encoding="UTF-8", xml_declaration=True, standalone=True)


def text_of(root):
    return "\n".join(
        "".join("".join(t.itertext()) for t in p.findall("./{*}run/{*}t"))
        for p in root.findall(".//{*}p")
    )


def extract(root):
    cells = [tc for tc in root.findall(".//{*}tc") if tc.get("name") == "body"]
    if len(cells) != 1:
        raise ValueError(
            'name="body"인 본문 셀이 정확히 한 개여야 합니다. 전체 문서를 대신 내보내지 않습니다.'
        )
    ps = [copy.deepcopy(p) for p in cells[0].findall("./{*}subList/{*}p")]
    if not ps:
        raise ValueError("본문 셀이 비어 있습니다.")
    if reserved(cells[0]):
        raise ValueError("보호된 본문 셀은 추출하지 않습니다.")
    sec = root.find("./{*}p/{*}run/{*}secPr")
    if sec is None:
        raise ValueError("구역 정보가 없습니다.")
    run = copy.deepcopy(sec.getparent())
    for node in list(run):
        if E.QName(node).localname != "secPr" and not (
            E.QName(node).localname == "ctrl" and node.find("./{*}colPr") is not None
        ):
            run.remove(node)
    for c in list(root):
        root.remove(c)
    ps[0].insert(0, run)
    for p in ps:
        p.set("pageBreak", "0") if p is ps[0] else None
        for cache in p.findall(".//{*}linesegarray"):
            cache.getparent().remove(cache)
        root.append(p)
    if any(
        E.QName(n).localname
        in {
            "pic",
            "ole",
            "header",
            "footer",
            "memo",
            "fieldBegin",
            "video",
            "script",
            "formObject",
        }
        for n in root.iter()
        if isinstance(n.tag, str)
    ):
        raise ValueError(
            "그림·필드 등이 포함된 원본은 기존 gian-quick으로 별도 검토하세요."
        )


SYSTEM_CELL = re.compile(
    r"결재|전결|대결|발신명의|시행번호|서명|직인|관인|공개구분|접수번호|approve|sign|stamp|seal|approval",
    re.I,
)


def reserved(cell):
    return SYSTEM_CELL.search(cell.get("name", "")) or cell.get("protect") in (
        "1",
        "true",
    )


def structure(root):
    return {tag: len(root.findall(".//{*}" + tag)) for tag in ("p", "tbl", "tc", "pic")}


def change(root, replacements, found):
    if not replacements:
        return
    regex = re.compile(
        "|".join(re.escape(k) for k in sorted(replacements, key=len, reverse=True))
    )
    for p in root.findall(".//{*}p"):
        groups = [[]]
        for run in p.findall("./{*}run"):
            for child in run:
                if E.QName(child).localname == "t" and not len(child):
                    if child.text:
                        groups[-1].append(child)
                else:
                    groups.append([])
        for nodes in groups:
            s = "".join(n.text for n in nodes)
            hits = list(regex.finditer(s))
            if not hits:
                continue
            if any(
                reserved(c) for c in p.iterancestors() if E.QName(c).localname == "tc"
            ):
                raise ValueError(
                    "보호된 칸이나 시스템 값이 교체 대상에 포함되어 있습니다."
                )
            bounds = []
            i = 0
            for node in nodes:
                bounds.append((i, i + len(node.text), node))
                i += len(node.text)
            for m in reversed(hits):
                found[m[0]] += 1
                for left, right, node in bounds:
                    if right <= m.start() or left >= m.end():
                        continue
                    node.text = (
                        node.text[: max(m.start() - left, 0)]
                        + (replacements[m[0]] if left <= m.start() else "")
                        + node.text[max(m.end() - left, 0) :]
                    )
            for cache in p.findall("./{*}linesegarray"):
                p.remove(cache)


def reuse(name, replacements, body_only):
    if not body_only and not replacements:
        raise ValueError("교체 문자열 또는 본문 추출을 지정하세요.")
    if len(replacements) > 50 or any(
        not k or len(k) > 240 or len(v) > 800 or "\n" in v
        for k, v in replacements.items()
    ):
        raise ValueError("교체할 단일 문단의 짧은 문자열만 지정하세요.")
    files, keys = read_input(name)
    if body_only and (len(keys) != 1 or any(f.startswith("BinData/") for f in files)):
        raise ValueError(
            "단일 구역·그림 없는 원본만 추출합니다. 복합 원본은 로컬 gian-quick body-copy를 사용하세요."
        )
    found = dict.fromkeys(replacements, 0)
    plain = []
    stats = []
    for k in keys:
        root = xml(files[k])
        if body_only:
            extract(root)
        before = structure(root)
        change(root, replacements, found)
        after = structure(root)
        if after != before:
            raise ValueError("본문의 문단·표·셀·그림 수가 달라졌습니다.")
        stats.append({"section": k, "before": before, "after": after})
        plain.append(text_of(root))
        files[k] = encode(root)
    if not all(found.values()):
        raise ValueError(
            "찾지 못한 문구가 있어서 저장을 취소했습니다. 띄어쓰기와 문단을 확인하세요."
        )
    txt = "\n".join(plain)
    guard(txt)
    if not txt.strip():
        raise ValueError("본문 텍스트를 확인할 수 없습니다.")
    files.pop("Preview/PrvImage.png", None)
    files["Preview/PrvText.txt"] = txt.encode()
    h = xml(files["Contents/content.hpf"])
    for elem in h.findall(".//{*}meta") + h.findall(".//{*}title"):
        if elem.get("name") not in ("CreatedDate", "ModifiedDate"):
            elem.text = ""
    files["Contents/content.hpf"] = encode(h)
    data = write_zip(files)
    result = {
        "validation": check(data),
        "matches": list(found.values()),
        "structure": stats,
        "structure_scope": "body" if body_only else "document",
        "mode": "body" if body_only else "revision",
        "warning": "서식·개인정보·주석·잔존 메타데이터를 사람이 대조하세요. 외부 전달용 비식별화 기능은 아닙니다.",
    }
    return {"본문.hwpx" if body_only else "수정본.hwpx": data}, result


def cells_for(root):
    for c in root.findall(".//{*}tc"):
        name = (c.get("name") or "").strip()
        if not name:
            continue
        ps = c.findall("./{*}subList/{*}p")
        why = ""
        if SYSTEM_CELL.search(name):
            why = "시스템 값"
        elif reserved(c) or any(
            reserved(a) for a in c.iterancestors() if E.QName(a).localname == "tc"
        ):
            why = "보호된 칸"
        elif len(ps) != 1 or not ps[0].findall("./{*}run/{*}t"):
            why = "단일 문단 텍스트 칸 아님"
        elif any(
            E.QName(node).localname not in ("p", "run", "t", "lineseg", "linesegarray")
            for node in ps[0].iter()
            if isinstance(node.tag, str)
        ):
            why = "복합 개체"
        yield name, c, why


def fields(filename):
    from collections import Counter

    files, keys = read_input(filename)
    rows = [(n, why) for k in keys for n, c, why in cells_for(xml(files[k]))]
    counts = Counter(x[0] for x in rows)
    return {
        "cells": [
            dict(
                name=n,
                count=counts[n],
                restriction="동일 이름 중복" if counts[n] > 1 else reason,
            )
            for n, reason in dict(rows).items()
        ],
        "note": "셀 값은 읽어 오지 않습니다. 보호·중복·복합 개체와 승인 관련 칸은 수동 확인하세요.",
    }


def fill(filename, values):
    if not 1 <= len(values) <= 80:
        raise ValueError("1~80개의 셀을 지정하세요.")
    files, keys = read_input(filename)
    roots = {k: xml(files[k]) for k in keys}
    allcells = [x for root in roots.values() for x in cells_for(root)]
    for key, v in values.items():
        guard(v)
        if len(v) > 2000 or not v.strip() or "\n" in v or "\r" in v or "\t" in v:
            raise ValueError("각 칸에 한 줄의 텍스트를 지정하세요.")
        match = [x for x in allcells if x[0] == key]
        if len(match) != 1 or match[0][2]:
            raise ValueError(
                "일치하지 않거나 보호·중복·복합 구조인 칸이 있습니다. 원본을 확인하세요."
            )
        cell = match[0][1]
        para = cell.find("./{*}subList/{*}p")
        ts = para.findall("./{*}run/{*}t")
        ts[0].text = v
        for n in ts[1:]:
            n.text = ""
        for cache in para.findall("./{*}linesegarray"):
            para.remove(cache)
    for k, r in roots.items():
        files[k] = encode(r)
    txt = "\n".join(text_of(r) for r in roots.values())
    guard(txt)
    files.pop("Preview/PrvImage.png", None)
    files["Preview/PrvText.txt"] = txt.encode()
    data = write_zip(files)
    return {"작성본.hwpx": data}, {
        "validation": check(data),
        "updated": list(values),
        "warning": "기존 양식의 첫 글자 모양을 따릅니다. 줄넘침·첨부·원본 정보를 확인하세요.",
    }
