# 동국 한글기안 MCP 0.3.0

동국대 문서 작성 흐름을 참고해 만든 비공식 한글 기안 도우미입니다. AI가 업무 요청을 해석하고 이 프로그램이 검토할 항목과 편집 가능한 한글 파일을 만듭니다. 별도 모델 API 키는 필요 없습니다. 전자결재 시스템에 로그인하거나 기안을 올리는 도구는 없습니다.

[0.3.0 설치 파일 다운로드](https://github.com/buenosiempre-cmd/dongguk-draft-mcp/releases/download/v0.3.0/dongguk-draft-mcp-0.3.0.zip) · [빠른 시작](docs/시작하기.md)

개인 PC에서 로컬로 사용합니다. 설치 압축을 영구 작업 폴더에 풀어 주세요. 폴더를 옮기면 가상환경과 MCP 클라이언트 설정을 새 경로에서 다시 만듭니다.

## 0.3.0에서 바로 해 볼 작업

[가상 원고와 실행 예제](samples/) · [가상 HWPX 결과물](examples/v0.3/)

- 통합기안문 전체와 본문을 각각 검사합니다. 로컬에서 Kordoc으로 렌더한 모든 쪽과 경고를 조판검토.html에서 확인하세요.
- 새 문서는 맑은 고딕으로 작성합니다. 기존 양식 사본은 원래 서식을 유지합니다. 기안문은 전체 검토본과 본문을 따로 만듭니다.
- G01~G19의 첫 문장과 입력 항목을 보강했습니다. G10은 회신용, G11은 요청용입니다. `draft_template`과 `draft_prepare`의 `values`로 항목과 수신자·제목·경유·기관명·붙임을 지정할 수 있습니다. 붙임은 한 줄에 하나씩 이름과 수량을 적습니다. `unused`가 남으면 키를 확인하세요.
- `body`에는 기존 문자열 또는 dgu-hwpx처럼 문단과 표를 섞은 배열을 넣습니다. [정산 예시](samples/settlement.json)의 표는 `rows`에 문자열 셀을 쓰며, `unit`은 표 위에 오른쪽 정렬합니다. `widths`는 열 너비의 상대 비율입니다. 마크다운 표 바로 앞에 독립 문단으로 `(단위: 원)`을 써도 됩니다.
- `expected_count`는 머리글과 마지막 합계·총계 행을 뺀 상세행 수입니다. `expected_totals`는 머리글별 원자료 정수 합계입니다. 상세행 합과 마지막 합계 행, 입력 기준의 차이를 검토 기록에 남깁니다. 소계가 섞이거나 숫자를 확인할 수 없으면 확인 대상으로 남기며 명시한 합계를 대조하지 못하면 생성을 중단합니다. 해당 값은 원장과 자동으로 연결되지 않습니다.
- `draft_bundle`은 연관된 기안 2~10안을 `drafts` 배열로 받아 로컬 파일과 안별 검토표를 만듭니다. 그룹웨어에 접속하지 않습니다. 화면에서의 복제·첨부 승계와 전결권은 미확인입니다.
- 기안 말미가 일부만 채운 표이면 마지막 내용 다음 셀에 ‘이하 빈칸’을 씁니다. 마지막 칸까지 채운 표에는 아래에 ‘끝.’을 씁니다. 일반 문서는 자동 끝 표시가 없습니다.

~~~sh
.venv/bin/python server.py review samples/settlement.json
.venv/bin/python server.py create samples/settlement.json
.venv/bin/python server.py bundle samples/bundle.json
.venv/bin/python server.py guide approval
.venv/bin/python scripts/smoke.py
~~~

## 설치와 연결

Python 3.12를 권장합니다. 3.11 이상을 사용하며 첫 설치에 패키지 다운로드가 필요합니다. 압축을 푼 dongguk-draft-mcp-0.3.0 폴더에서 터미널을 여세요.

**쪽별 미리보기를 사용하려면** Node.js와 npm이 설치된 환경에서 `npm install -g kordoc@4.25.41`을 실행하고 `kordoc --version`을 확인하세요. 이미 설치했다면 이 단계는 생략합니다. MCP를 실행하는 앱에서도 `kordoc`이 PATH에 있어야 합니다. 없으면 문서 생성과 구조 검사는 수행하고 렌더 검사는 ‘미검증’으로 표시합니다.

**이전 버전 사용자**는 새 폴더에 설치한 뒤 기존 클라이언트의 dongguk-draft 실행 경로와 server.py 경로를 새 local-config에 맞추고 재연결하세요. 기존 입력과 결과는 그대로 유지됩니다.

macOS에서 압축 파일의 한글 이름이 깨지면 Finder에서 ZIP을 더블클릭하거나 `ditto -x -k dongguk-draft-mcp-0.3.0.zip .`으로 풀어 주세요.

**macOS · Linux**

~~~sh
bash install-mac.command
.venv/bin/python server.py create samples/pilot.json
~~~

**Windows PowerShell**

~~~powershell
.\install-win.cmd
.\.venv\Scripts\python.exe server.py create samples\pilot.json
~~~

설치기는 전용 가상환경에 의존성을 설치하고 시험한 다음 local-config 폴더에 연결 예시를 만듭니다. 샘플은 홈 폴더의 DonggukDrafts/output 안에 작업별로 저장됩니다. 개인 PC의 원본은 DonggukDrafts/input 바로 아래에 복사해 두세요. DGD_HOME으로 두 폴더의 상위 위치를 바꿀 수 있습니다.

**앱 등록**은 아래에서 사용하는 앱 이름만 남겨 실행합니다. Windows에서는 앞부분을 .\.venv\Scripts\python.exe 로 바꾸세요.

~~~sh
.venv/bin/python install.py --only-config --register codex claude
~~~

Cursor를 쓰는 경우 등록 대상에 cursor를 추가할 수 있습니다. 기존 설정은 보존합니다. Codex·Claude Code는 각 CLI가 PATH에 있어야 합니다. 대상 에이전트 세션 밖의 터미널을 권장합니다. 같은 이름이 있으면 자동 교체하지 않습니다. JSON에 주석이 있거나 CLI 경로가 다르면 local-config/mcp.json의 dongguk-draft 항목 또는 codex.toml을 앱 설정에 직접 병합합니다. 설정 전체를 덮어쓰지 마세요. 새 세션에서 draft_template으로 G11을 조회하세요. 로컬 명령을 지원하는 에이전트는 아래 CLI 예제를 사용할 수 있습니다. Grok Bot의 앱 내 MCP 연결은 미검증입니다.

## 바로 해 볼 지시문

> 동국 한글기안으로 부서별 교육 수요 조사 협조 요청을 기안해 줘. G11을 사용해. 수신자는 수신자 참조, 제출 방법은 그룹웨어 회신이야. 미정인 기한은 [제출 기한]으로 남겨. 붙임은 교육 수요 조사서 1부야. 근거와 미정 사항은 본문과 분리해 보여 줘. 전체 기안문과 본문 HWPX를 만들고 상신하지 마.

> 일반 한글 문서로 월간 업무회의 자료를 만들어 줘. 안건, 담당, 조치일을 표로 넣어. 확정되지 않은 날짜는 [확인 필요]로 적어 줘.

원본 사본을 input에 두고 “draft_reuse로 양식.hwpx의 ‘지난달 제목’을 ‘이번달 제목’으로 모두 바꿔 새 파일로 만들어 줘”라고 지시할 수도 있습니다. 글자 모양이 나뉜 일반 문구도 지원합니다. 위치가 여러 곳이면 전부 바뀝니다. 그림·주석·기록까지 비식별화하는 기능은 없습니다.

## 도구와 범위

| 호출 | 동작 |
|---|---|
| draft_template | 빈 코드로 19가지 유형 목록, 코드와 values로 작성 골격 제공 |
| draft_prepare | 코드와 규정·재무 검색어, 팀 카드 ID로 양식과 자료 후보 동시 조회 |
| draft_lookup | rules, citations, finance, team 중 한 출처 조회. 기본은 미연결 |
| draft_amount | 원 단위 정수를 숫자와 한글로 병기 |
| draft_review | 날짜·요일, 금액 짝, 미정값, 근거 누락·상충 후보 점검 |
| draft_create | 기안문.hwpx, 본문.hwpx, 검토.json 또는 일반 문서.hwpx와 검토.json 생성 |
| draft_bundle | 로컬에서 관련된 안별 HWPX와 묶음검토.json 생성 |
| draft_reuse | 로컬에서 지정 HWPX를 새 사본으로 수정하거나 body 셀을 분리 |
| draft_get_file · draft_forget | 공용 서버에서 본인의 결과물 한 건을 받거나 폐기 |

기안문은 기관·부서, 수신자, 경유, 제목, 내용을 포함하는 검토본입니다. 결재선·시행번호·관인·주소·공개구분을 복제하지 않습니다. 기관명은 department로 설정합니다. **본문.hwpx**는 상단을 빼고 본문과 표·붙임 표시·끝만 포함합니다. 실제 첨부파일은 별도입니다. 새 문서에는 기안기 원본 양식의 body 셀이 없으므로 이미 함께 생성된 본문 파일을 쓰세요.

- 표는 파이프 또는 탭으로 구분한 동일 열 수의 단순 표입니다. 머리글 포함 2행 이상, 최대 16열, 전체 1,600칸입니다. 데이터 15행마다 머리글을 반복합니다. 실제 한글의 쪽 나눔과 너비는 확인하세요.
- 일반 문서는 kind를 document로 지정합니다. 굵게 표시, 마크다운 제목과 항목 기호를 지원합니다. 구형 HWP는 먼저 HWPX 사본으로 변환하세요.
- 근거 발췌는 검토용 JSON에 분리합니다. 미확정값이 있어도 초안은 생성합니다. 날짜 또는 한글 병기 오류, 일부 식별번호 패턴은 생성을 중단합니다. 개인정보 검출은 부분적인 정규식 검사입니다.
- 입력은 사용 중인 AI에도 보입니다. 구체적인 개인 급여·계좌·비밀번호·실제 민원 자료를 테스트에 넣지 마세요. 결과물 보관·파기는 사용 부서가 관리합니다.

## 기본 기안 양식과 검토

일반 기안은 `kind`를 생략하거나 `"approval"`을 지정합니다. 서울캠퍼스 통합기안문에서 확인한 기관명·수신자·경유·제목 칸을 사용합니다. 전체 검토본에 기관명은 가운데, 제목은 12pt 굵게 표시합니다. 표제부 아래 본문은 여러 쪽으로 흐를 수 있습니다. `review.groupware_fields`에서 `organ`, `recipient`, `via`, `doctitle` 값을 확인하고 웹한글의 `body`에는 본문 전용 파일을 사용합니다. 실제 결문·결재선·로고 등은 그룹웨어 양식에서 관리합니다.

기안문 생성 시 [동국대학교 문서규정](https://rule.dongguk.edu/lmxsrv/law/lawFullView.srv?SEQ=82&SEQ_HISTORY=3778) 제8·13·14·15조와 일괄기안 제18조(2026. 9. 23. 시행)를 기준으로 표기와 구성을 점검합니다. 기준본은 2026. 12. 21. 동국규정 MCP로 대조했습니다. 규정 개정과 개별 기안에 인용한 근거는 별도로 대조하세요.

- 자료 요청은 제출 기한과 방법, 회신은 관련 문서, 정산은 금액과 집계 내역을 확인합니다. 항목 기호의 순서, 계층, 날짜·시각·금액 표기, 붙임 번호와 수량, 끝 표시를 점검합니다. 오류와 경고는 `errors`, `warnings`, 미정값은 `unresolved`에 표시합니다.
- `draft_create`는 사전에 `draft_review`를 호출하지 않아도 두 파일의 구조와 표 넘침을 점검하고 Kordoc으로 모든 쪽을 렌더합니다. `review.layout`에 파일별 쪽수와 빈 쪽, 글자 겹침·잘림 위험, 표 단위 위치, 텍스트 누락 의심 사항을 기록합니다. `draft_bundle`도 각 안에 적용합니다.
- 로컬 응답의 `previews`에 담긴 `조판검토.html`을 열면 확인할 사항과 두 파일의 모든 쪽을 볼 수 있습니다. Kordoc CLI가 없거나 렌더에 실패한 파일은 ‘미검증’으로 표시합니다. 한컴과 웹한글의 글꼴·쪽 경계, 실제 수신처·결재선·붙임 실물은 최종 확인 대상입니다.

## 자료 요청 기안문 서식

- 상세 기준이 별도 붙임에 있으면 `1. 관련 근거 [붙임7]`처럼 쓰세요. 기안문에서 번호가 붙은 제목과 끝의 붙임 번호를 같은 문단에 배치하고, 제목은 굵게, 붙임 번호는 보통 글씨로 기록합니다. `G11`을 사용할 때는 `values`의 `관련 문서`에 `[붙임7]`을 넣고, 일치하는 붙임 목록을 지정합니다. 제목 바로 아래 같은 번호를 다시 안내하는 `※ 상세 내용은 붙임7 참조` 문구는 생략합니다.
- 요청사항 표의 `※` 설명은 행마다 핵심 조건 한 줄로 적고, 상세 기준은 붙임에 둡니다. 셀 안 개행 하나로 항목과 설명을 나눌 수 있습니다. 열이 좁아 핵심 설명이 접힐 때는 문구와 열 너비를 조정하세요.
- 데이터 셀에 `※`가 있는 기안문 표는 기본으로 `"cell_padding_v": 235`, `"cell_line_spacing_pct": 133`을 적용합니다. 2줄 행 3130, 3줄 행 4460 HWPUNIT이 기준입니다. 직접 지정한 값이 우선하며, 열 너비와 내용에 따라 실제 줄 수가 늘어날 수 있습니다. [요청사항 표 예제](samples/request-compact.json)

## 붙임·참고문서 서식

`draft_create`에 `kind: "document"`를 지정합니다. [입력 예제](samples/attachment.json)에는 붙임 7 라벨, 17pt 가운데 제목, 괄호 부제, 색상 강조와 여러 줄 표 셀이 들어 있습니다.

| 입력 | 적용 |
|---|---|
| `document_style.orientation` | 기본 `"portrait"`는 A4 세로, `"landscape"`는 A4 가로입니다. 표와 열의 너비는 방향과 좌우 여백을 반영해 계산합니다. |
| `document_style.page_margin_top_mm`, `page_margin_bottom_mm`, `page_margin_left_mm`, `page_margin_right_mm` | 위·아래·왼쪽·오른쪽 여백을 mm 단위로 개별 지정합니다. 생략한 값은 기존 기본값인 위아래 각각 4252, 좌우 각각 5669 HWPUNIT입니다. |
| `document_style.page_margin_header_mm`, `page_margin_footer_mm` | 머리말·꼬리말 여백을 mm 단위로 개별 지정합니다. 생략한 값은 각각 2834 HWPUNIT입니다. |
| `document_style.attachment_number` | 문서 맨 위 왼쪽에 ‘붙임 N’을 표시합니다. |
| `document_style.title_align`, `title_size_pt` | 제목의 정렬과 글자 크기입니다. 기본 가운데 굵게 17pt입니다. |
| `document_style.subtitle` | 제목 아래 가운데에 10pt 괄호 부제를 표시합니다. 붙임 번호는 10pt 굵게, 소제목은 12pt 굵게입니다. |
| `document_style.heading_space_before_pt`, `heading_space_after_pt` | `## 소제목`의 앞뒤 간격입니다. 기본 앞 8pt, 뒤 3pt입니다. |
| `document_style.table_heading_gap_pt` | 표 바로 뒤에 소제목이 올 때 표 자체의 아래 여백으로 적용합니다. 기본 6pt입니다. |
| `col_aligns` | 표 객체에 `["center", "justify", "right"]`처럼 열 수만큼 지정합니다. `left`, `center`, `right`, `justify`(양쪽 정렬)를 지원합니다. 데이터 행에 적용되며 머리행은 가운데 정렬입니다. |
| `cell_valign` | 표 객체에 `"top"`, `"center"`, `"bottom"` 중 하나를 지정합니다. 기본 `"center"`는 머리행, 데이터 행, 여러 줄 셀에 공통으로 적용됩니다. |
| `row_spans` | 일반 문서의 구조화 표에서 `[{"row":2,"col":1,"span":2}]`처럼 세로 병합을 지정합니다. 머리행을 1행으로 세며 첫 데이터 행은 2행입니다. 병합 시작 칸 아래는 빈 문자열로 둡니다. [병합 예제](samples/attachment-rowspan.json) |
| `cell_padding_v`, `cell_line_spacing_pct` | `document_style`에 문서 전체 값을 지정합니다. 표 객체에 같은 이름으로 쓰면 그 표에서 우선합니다. 일반 문서 기본값은 위아래 각각 425 HWPUNIT, 줄간격 140%입니다. 예시 `340`, `135`. |
| `**문구**`, `[color=#1F4E79]문구[/color]` | 본문과 표 셀의 부분 굵게와 색상입니다. 같은 문단 안에서 함께 사용할 수 있습니다. |
| 구조화 표의 `rows` 셀에 `\n` | 줄마다 독립 문단으로 작성합니다. CRLF와 셀 내부의 빈 줄도 지원합니다. |

여백은 `0`과 소수점을 포함한 mm 숫자로 입력할 수 있습니다. 지정한 값은 가장 가까운 HWPUNIT 정수로 반올림합니다. 아래 예제는 위·아래·좌우 여백만 지정합니다.

```json
{
  "kind": "document",
  "title": "붙임7 관련 법령",
  "document_style": {
    "orientation": "landscape",
    "page_margin_top_mm": 12.5,
    "page_margin_bottom_mm": 12.5,
    "page_margin_left_mm": 15,
    "page_margin_right_mm": 15
  },
  "body": [{"rows": [["항목", "내용"], ["관계 법령", "검토 내용"]]}]
}
```

일반 문서의 표는 머리행을 반복하며 쪽 경계에서 행 단위로 나뉩니다. 일반 문서 표의 셀 문단에 한글 어절 나눔과 영문 단어 나눔을 적용합니다. 한컴 동작에 맞춰 한글 HWPX 속성은 `BREAK_WORD`, 영문은 `KEEP_WORD`로 기록합니다. 어절 하나가 열 너비보다 긴 경우에는 열 너비를 늘리거나 어절 경계에 직접 줄바꿈을 지정할 수 있습니다. 한 행이 한 쪽보다 긴 표는 해당 표에 `"split_rows": true`를 지정해 셀 안에서도 쪽을 나눌 수 있습니다. 결재 기안문은 기존 15행 단위 표 구성을 유지합니다.

새 쪽에서 시작할 내용 앞에 `<<<쪽나눔>>>`를 단독 줄로 넣습니다. 구조화 본문 배열에서는 독립 문자열 블록으로 넣으세요. 표 바로 앞이면 표나 표의 단위 표시부터 새 쪽이 시작됩니다. 배치한 내용이 한 쪽에 들어가지 않으면 자연스럽게 추가 쪽이 생깁니다. [2쪽 A4 가로 예제](samples/attachment-landscape.json)

~~~sh
.venv/bin/python server.py create samples/attachment.json
~~~

## 명령 실행형 에이전트

~~~sh
.venv/bin/python server.py doctor
.venv/bin/python server.py templates G11
.venv/bin/python server.py review samples/pilot.json
.venv/bin/python server.py create samples/normal.json
.venv/bin/python server.py body-copy 양식.hwpx
.venv/bin/python server.py reuse 양식.hwpx --changes replacements.json
.venv/bin/python tests/test_suite.py
~~~

replacements.json은 {"이전 문구":"새 문구"} 형식입니다. create와 review는 표준입력(-)도 받습니다. 입력 파일을 공유 폴더에 남길 필요가 없습니다. 에이전트에는 업무에 필요한 명령과 위치만 허용하세요.

[공용 운영과 인증](docs/공용운영.md) · [연동 명세](docs/연동명세.md) · [검증 기록](docs/검증.md)

assets/skeleton.json은 python-hwpx 7.3.2의 빈 문서와 표를 바탕으로 글꼴·문단·표·여백·메타데이터를 수정한 틀입니다. Apache 2.0 고지는 assets/LICENSE 및 assets/NOTICE에 포함했습니다.

## 양식함과 새 기안의 차이를 시험하기

- **기안 경로 안내**　draft_guide에 new, form, reuse, multi, approval, submit, recall, send 중 하나를 주면 경로·점검 목록·확인 수준을 받습니다. 로그인된 화면을 원격 제어하지 않습니다.
- **전용 양식**　HWPX 사본을 추출할 수 있는 경우에 한해 로컬 input 폴더에 두세요. draft_fields가 이름 있는 표 셀과 편집 제한을 열거합니다. draft_fill은 고유 이름이 있는 단일 문단 셀을 첫 글자의 서식으로 채우고 작성본.hwpx를 만듭니다. 일반 텍스트 이외의 개체, 복수 문단, 보호·중복 및 일부 결재 관련 셀은 거부합니다. 웹 전용 필드·전자서명·시스템 값은 직접 확인하세요.
- **연습**　설치 폴더에서 .venv/bin/python samples/make_form.py를 한 번 실행한 뒤 AI에게 “연습양식.hwpx의 칸을 조회하고 부서는 교육담당부서, 교육명은 문서 작성 실습, 희망일은 미정, 인원은 5명으로 작성해 줘”라고 요청하세요. 공식 양식이 아닌 실습용입니다.
- **새 기안**　draft_create에 제목·수신자·본문·붙임을 전달합니다. 본문 사본을 별도로 만들므로 표를 클립보드로 옮길 필요가 없습니다. 웹한글 끼워 넣기는 기존 로컬 도구의 별도 실증 대상입니다.

[교직원용 시작 안내](docs/시작하기.md) · [공개 예제](examples/v0.3/)에서 가상 HWPX와 검토 기록을 확인할 수 있습니다.

## 배포 범위

GitHub에서는 소스 코드와 로컬 설치 파일을 제공합니다. 운영 중인 공용 MCP 서버 주소는 없습니다. [공용 서버 구성 예시](docs/공용운영.md)
