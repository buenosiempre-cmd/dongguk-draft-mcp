"""실제 교내 양식과 별개인 실습용 표 양식. 개인 PC에 예시만 새로 생성."""

import io, sys, zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from writer import Draft, render, check, write_zip
from reuse import home, xml, encode


def generate():
    directory = home() / "input"
    if directory.is_symlink():
        raise ValueError("연결 폴더는 사용할 수 없습니다.")
    directory.mkdir(parents=True, exist_ok=True)
    dest = directory / "연습양식.hwpx"
    b = render(
        Draft(
            title="교육 신청서 (연습 양식)",
            kind="document",
            body="신청 항목을 확인하고 필요한 정보만 기재해 주세요.\n\n| 항목 | 신청 내용 |\n| 부서 | [부서] |\n| 교육명 | [교육명] |\n| 희망일 | [희망일] |\n| 인원 | [인원] |",
        )
    )
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        files = {k: z.read(k) for k in z.namelist()}
    k = "Contents/section0.xml"
    root = xml(files[k])
    for cell, name in zip(
        root.findall(".//{*}tc")[3::2],
        ["부서", "교육명", "희망일", "인원"],
        strict=True,
    ):
        cell.set("name", name)
    files[k] = encode(root)
    data = write_zip(files)
    check(data)
    with dest.open("xb") as f:
        f.write(data)
    print(dest)


if __name__ == "__main__":
    generate()
