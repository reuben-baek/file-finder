#!/usr/bin/env python3
"""file-finder: 내 맥에서 파일을 찾아주는 CLI 툴.

두 단계로 동작한다.
  1) index  : 폴더를 훑어 파일명들로 '접미사 배열(suffix array)' 색인을 만든다.
  2) search : 색인을 이진탐색해 파일명 부분 문자열을 O(m log N)으로 찾는다.
              (m=검색어 길이, N=전체 파일명 텍스트 길이)

기본 검색 대상은 ~/Downloads, 색인 파일은 ~/.file-finder/index.json 이다.
"""

import argparse
import bisect
import json
import os
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

DEFAULT_DIR = Path.home() / "Downloads"
INDEX_DIR = Path.home() / ".file-finder"
INDEX_PATH = INDEX_DIR / "index.json"
INDEX_VERSION = 2

# 파일명 사이 구분자. 파일명에는 절대 들어갈 수 없는 널 문자라
# 검색어가 파일 경계를 넘어 매칭되는 것을 막아준다.
SEP = "\x00"


def _norm(text: str) -> str:
    """비교용으로 정규화: 유니코드 NFC 통일 + 소문자.

    macOS 파일시스템은 한글 파일명을 NFD(자모 분리) 형태로 저장하는 반면
    터미널 입력은 보통 NFC(조합형)라, 정규화 없이 비교하면 한글이 안 맞는다.
    """
    return unicodedata.normalize("NFC", text).lower()


# --------------------------------------------------------------------------- #
# 접미사 배열 구축 / 검색
# --------------------------------------------------------------------------- #
def build_suffix_array(s: str):
    """prefix-doubling으로 접미사 배열을 만든다. O(N log^2 N).

    반환값 sa: s의 모든 시작 위치를, 그 위치에서 시작하는 접미사의
    사전순으로 정렬한 리스트.
    """
    n = len(s)
    if n == 0:
        return []

    sa = list(range(n))
    rank = [ord(c) for c in s]
    tmp = [0] * n
    k = 1
    while True:
        def key(i):
            return (rank[i], rank[i + k] if i + k < n else -1)

        sa.sort(key=key)
        tmp[sa[0]] = 0
        for i in range(1, n):
            tmp[sa[i]] = tmp[sa[i - 1]] + (1 if key(sa[i]) != key(sa[i - 1]) else 0)
        rank[:] = tmp
        if rank[sa[-1]] == n - 1:  # 모든 순위가 유일해지면 정렬 완료
            break
        k <<= 1
    return sa


def _suffix_slice(text: str, pos: int, length: int) -> str:
    """text의 pos부터 length 글자. 비교용(검색어와 같은 길이만 잘라 봄)."""
    return text[pos:pos + length]


def sa_range(text: str, sa, keyword: str):
    """접미사 배열에서 keyword로 '시작하는' 접미사들의 구간 [lo, hi)를 찾는다.

    두 번의 이진탐색으로 하한/상한을 찾으므로 O(m log N).
    """
    m = len(keyword)

    # 하한: keyword 이상인 첫 접미사
    lo, hi = 0, len(sa)
    while lo < hi:
        mid = (lo + hi) // 2
        if _suffix_slice(text, sa[mid], m) < keyword:
            lo = mid + 1
        else:
            hi = mid
    start = lo

    # 상한: keyword를 접두사로 갖는 마지막 다음. 즉 접두사가 keyword보다 큰 첫 위치.
    lo, hi = start, len(sa)
    while lo < hi:
        mid = (lo + hi) // 2
        if _suffix_slice(text, sa[mid], m) <= keyword:
            lo = mid + 1
        else:
            hi = mid
    return start, lo


# --------------------------------------------------------------------------- #
# 색인 만들기 / 저장 / 로드
# --------------------------------------------------------------------------- #
def build_index(root: Path, recursive: bool = True) -> dict:
    """root 아래 파일을 훑어 접미사 배열 색인을 만든다."""
    files = []

    if recursive:
        walker = os.walk(root)
    else:
        walker = [(str(root), [], [p.name for p in root.iterdir() if p.is_file()])]

    for dirpath, _dirnames, filenames in walker:
        for name in filenames:
            full = Path(dirpath) / name
            try:
                st = full.stat()
            except OSError:
                continue  # 접근 불가 파일(깨진 심볼릭 링크 등)은 건너뜀
            files.append(
                {
                    "path": str(full),
                    "name": name,
                    "modified": datetime.fromtimestamp(st.st_mtime).strftime(
                        "%Y-%m-%d %H:%M:%S"
                    ),
                    "mtime": st.st_mtime,
                    "size": st.st_size,
                }
            )

    # 정규화한 파일명들을 구분자로 이어붙이고, 각 파일의 시작 오프셋을 기록.
    text_parts = []
    starts = []  # starts[i] = files[i]의 텍스트 시작 위치
    offset = 0
    for e in files:
        starts.append(offset)
        norm = _norm(e["name"])
        text_parts.append(norm)
        offset += len(norm) + len(SEP)  # 파일명 뒤에 구분자 한 글자
    text = SEP.join(text_parts)

    sa = build_suffix_array(text)

    return {
        "version": INDEX_VERSION,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "root": str(root),
        "recursive": recursive,
        "count": len(files),
        "files": files,
        "text": text,     # 접미사 배열이 가리키는 원본 텍스트
        "starts": starts,  # 파일 시작 오프셋 (files와 같은 순서)
        "sa": sa,          # 접미사 배열
    }


def save_index(index: dict, path: Path = INDEX_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, indent=2)
        f.write("\n")


def load_index(path: Path = INDEX_PATH) -> dict:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def search_index(index: dict, keyword: str):
    """색인(접미사 배열)에서 파일명 부분 문자열 매칭을 O(m log N)으로 찾는다."""
    keyword_norm = _norm(keyword)
    if not keyword_norm:
        return []

    text = index["text"]
    sa = index["sa"]
    starts = index["starts"]

    lo, hi = sa_range(text, sa, keyword_norm)

    # 매칭된 접미사 시작 위치 -> 어떤 파일인지 역매핑 (starts에 이진탐색).
    seen = set()
    result_ids = []
    for i in range(lo, hi):
        pos = sa[i]
        file_id = bisect.bisect_right(starts, pos) - 1
        if file_id not in seen:
            seen.add(file_id)
            result_ids.append(file_id)

    return [index["files"][i] for i in result_ids]


# --------------------------------------------------------------------------- #
# 서브커맨드 핸들러
# --------------------------------------------------------------------------- #
def cmd_index(args) -> int:
    root = args.dir.expanduser()
    if not root.is_dir():
        print(f"오류: 폴더를 찾을 수 없습니다: {root}", file=sys.stderr)
        return 1

    start = time.time()
    index = build_index(root, recursive=not args.no_recursive)
    save_index(index)
    elapsed = time.time() - start

    print(f"색인 완료: {index['count']}개 파일 ({elapsed:.2f}초)")
    print(f"  대상 폴더      : {root}")
    print(f"  접미사 배열 크기: {len(index['sa'])}")
    print(f"  색인 파일      : {INDEX_PATH}")
    return 0


def cmd_search(args) -> int:
    if not INDEX_PATH.exists():
        print(
            "색인이 없습니다. 먼저 색인을 만드세요:\n"
            "  python3 file_finder.py index",
            file=sys.stderr,
        )
        return 1

    index = load_index()
    matches = search_index(index, args.keyword)

    if not matches:
        print(f"'{args.keyword}'와(과) 일치하는 파일이 없습니다. (색인: {index['count']}개)")
        return 0

    for e in sorted(matches, key=lambda x: x["path"]):
        print(e["path"])

    print(
        f"\n총 {len(matches)}개 파일을 찾았습니다. "
        f"(색인 {index['count']}개 / 생성 {index['created_at']})",
        file=sys.stderr,
    )
    return 0


# --------------------------------------------------------------------------- #
# 인자 파싱
# --------------------------------------------------------------------------- #
def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        prog="file-finder",
        description="맥에서 접미사 배열 색인을 만들어 파일명으로 빠르게 찾아준다.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_index = sub.add_parser("index", help="폴더를 훑어 접미사 배열 색인을 만든다")
    p_index.add_argument(
        "-d", "--dir", type=Path, default=DEFAULT_DIR,
        help=f"색인할 폴더 (기본: {DEFAULT_DIR})",
    )
    p_index.add_argument(
        "--no-recursive", action="store_true",
        help="하위 폴더는 색인하지 않고 최상위만",
    )
    p_index.set_defaults(func=cmd_index)

    p_search = sub.add_parser("search", help="색인에서 파일명 부분 문자열로 검색한다")
    p_search.add_argument("keyword", help="파일명에 포함된 검색어 (부분 일치, 대소문자 무시)")
    p_search.set_defaults(func=cmd_search)

    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
