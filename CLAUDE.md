# file-finder

내 맥에서 파일을 찾아주는 CLI 툴. 폴더를 훑어 **접미사 배열(suffix array)** 색인을
만들어 두고, 파일명 부분 문자열 검색을 **O(m log N)** 으로 빠르게 수행한다.
(m = 검색어 길이, N = 전체 파일명 텍스트 길이) 기본 대상은 `~/Downloads`.

## 사용법

두 단계로 동작한다: 먼저 색인을 만들고(`index`), 색인에서 검색한다(`search`).

```bash
# 1) 색인 만들기 (폴더를 실제로 훑는 유일한 단계)
python3 file_finder.py index                     # ~/Downloads 색인
python3 file_finder.py index -d ~/Documents      # 다른 폴더 색인
python3 file_finder.py index --no-recursive      # 하위 폴더 제외, 최상위만

# 2) 색인에서 검색 (디스크 안 훑고 색인 파일만 읽음)
python3 file_finder.py search 마라톤              # 파일명에 '마라톤' 포함
python3 file_finder.py search pdf
```

### 옵션

| 명령 / 옵션 | 설명 |
| --- | --- |
| `index` | 폴더를 훑어 접미사 배열 색인을 만든다 |
| `index -d`, `--dir` | 색인할 폴더 (기본: `~/Downloads`) |
| `index --no-recursive` | 하위 폴더는 색인하지 않고 최상위만 |
| `search <검색어>` | 색인에서 파일명 부분 문자열 검색 (부분 일치, 대소문자 무시) |

### 짧은 명령어로 등록 (선택)

`~/.zshrc` 에 alias 를 추가한다:

```bash
alias ff='python3 /Users/reuben.b/reuben-workspace/file-finder/file_finder.py'
# 이후 'ff index', 'ff search 마라톤' 처럼 사용
```

## 동작 방식 / 주요 내용

- **부분 문자열 매칭 + 대소문자 무시**: 검색어가 파일명 어디에 있든 매칭된다
  (예: `마라톤` → `TCS시드니마라톤...` 도 찾음).
- **색인은 접미사 배열**: `index` 시 모든 파일명(정규화)을 널 구분자(`\x00`)로
  이어붙인 텍스트를 만들고, 그 위에 접미사 배열을 **prefix-doubling(O(N log²N))**
  으로 구축한다. 나이브한 O(N²) 메모리 방식을 피한다.
- **검색은 이진탐색**: `search` 시 접미사 배열에서 검색어로 시작하는 접미사 구간을
  이진탐색 2번으로 찾아(**O(m log N)**), 매칭 위치를 각 파일로 역매핑한다.
  즉 색인을 선형으로 훑지 않는다.
- **macOS 한글 파일명 처리**: macOS는 한글 파일명을 NFD(자모 분리)로 저장하는 반면
  터미널 입력은 보통 NFC(조합형)라, 비교 전에 양쪽을 `unicodedata.normalize("NFC", ...)`
  + 소문자로 정규화한다(`_norm`). 색인 시점에 미리 정규화해 저장한다.
- **색인 파일**: `~/.file-finder/index.json` (사람이 읽기 좋게 `indent=2`, 한글 그대로).
  각 파일은 `path`, `name`, `modified`(읽기 좋은 날짜), `mtime`(정렬/필터용 타임스탬프),
  `size` 를 담고, 색인 전체는 `text` / `starts` / `sa`(접미사 배열)를 함께 저장한다.
- 결과는 경로순 정렬로 출력하고, 마지막에 찾은 개수와 색인 생성 시각을 요약한다.

### 트레이드오프

- **한 번 색인, 여러 번 검색**에 최적화되어 있다. 색인 이후 추가·삭제된 파일은
  다시 `index` 를 돌려야 반영된다.
- 색인 구축에 O(N log²N) 비용을 미리 치르는 대신, 이후 검색이 로그 시간이다.
- 색인 파일이 파일 목록만 담던 때보다 커진다(`text` + `sa` + `starts` 저장).

## 성능 벤치마크 — O(n) vs O(m log N)

같은 데이터에서 brute-force 부분 문자열 스캔(O(n))과 접미사 배열 검색(O(m log N))의
**검색 시간만** 비교. 검색어당 300회 평균, 단위 µs. (rare 검색어로 결과 수집 비용 배제)

| 파일 수 | 텍스트 길이 N | brute **O(n)** | suffix **O(m log N)** | 배속 |
| ---: | ---: | ---: | ---: | ---: |
| 1,000 | 23K | 27.5 µs | 1.6 µs | 17× |
| 5,000 | 122K | 155 µs | 2.2 µs | 71× |
| 20,000 | 499K | 661 µs | 2.5 µs | 269× |
| 50,000 | 1.27M | 1,581 µs | 2.7 µs | 588× |
| 100,000 | 2.54M | 3,192 µs | 2.8 µs | 1,125× |

- **brute-force**: N이 약 100배 커지면 시간도 약 116배 → 선형(O(n)).
- **suffix array**: 같은 구간에서 1.6→2.8 µs, 약 1.75배만 증가 → 로그(O(log N)).
- 규모가 클수록 이점이 커진다: 1천 개 17× → 10만 개 1,125×.
- 주의: 색인 **구축** 비용은 별도이며(O(N log²N)), 위 표는 검색 시간만 비교한 것이다.

## 코드 구조

`file_finder.py` 단일 파일.

- `_norm(text)` — 비교용 정규화 (NFC + 소문자)
- `build_suffix_array(s)` — prefix-doubling 접미사 배열 구축
- `sa_range(text, sa, keyword)` — 검색어로 시작하는 접미사 구간을 이진탐색으로 찾음
- `build_index(root, recursive)` — 파일 훑기 + 텍스트/오프셋/접미사 배열 생성
- `save_index` / `load_index` — 색인 JSON 저장·로드
- `search_index(index, keyword)` — 접미사 배열 검색 + 파일 역매핑
- `cmd_index` / `cmd_search` — 서브커맨드 핸들러
- `parse_args` / `main` — 인자 파싱, 진입점

## 향후 추가 예정

- **확장자 필터** (`--ext pdf` 처럼 특정 타입만)
- **수정 날짜 필터** (최근 N일 이내 — `mtime` 활용)
- **파일 내용 검색** (텍스트 파일 내부 grep)
- **증분 색인** (변경분만 갱신)
