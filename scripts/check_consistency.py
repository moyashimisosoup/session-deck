#!/usr/bin/env python3
"""Session Deck 台帳・チェックポイント整合性検査（読み取り専用）.

検査対象:
  - docs/APP_PORTFOLIO.md の A節（リポジトリ確認済みのアプリ）
  - docs/PORTFOLIO_REVIEW_CHECKPOINTS.json

設計方針（所有者の依頼・既存の仕組みに沿う）:
  - Python 標準ライブラリのみ。ネットワーク・GitHub API は使わない。
  - 台帳のパースは既存 scripts/collect_portfolio.py の parse_ledger と
    同じ約束に従う（A節は "## A. " から "## B. " まで、行頭の "| APP-xxx |" が
    ID、4列目（開発正本）の GitHub リンクが repo）。
  - 確定エラー (ERROR) と警告候補 (WARNING) を区別する。
    意図的な欠番（APP-029〜031）や将来の日付は機械的に異常と断定せず
    WARNING に留める。日付付き検証記録の中の数字は件数検査の対象外。
  - このスクリプトは検査だけを行い、ファイルを一切書き換えない。

使い方:
  python3 check_consistency.py <台帳.md> <チェックポイント.json> [--today YYYY-MM-DD] [--json]
                               [--json-out PATH]

  --json-out PATH: 公開ダッシュボード（portfolio.html の運用状況パネル）向けの
  集計 JSON を PATH に書き出す。内容は公開台帳・公開 checkpoints から
  機械的に導ける集計だけに限り、個別の警告文には公開台帳の行への参照のみを
  含む（非公開情報は一切含まない）。

終了コード:
  0 = ERROR なし（WARNING があっても 0）
  1 = ERROR が 1 件以上ある（JSON が読めない・ファイルが読めない場合を含む）
  2 = 使い方の誤り（引数の不足・--today の形式不正）
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# 既知の前提（所有者により確定済み。変わったらここだけ直す）
# ---------------------------------------------------------------------------
# APP-027・028 は 2026-12-09 に今回限りの例外として遡及登録された。
# APP-029〜031 は欠番のままで、再利用しない。次回以降の新規採番は APP-039 以降。
KNOWN_GAPS = frozenset({29, 30, 31})

APP_ID_RE = re.compile(r"^APP-\d{3}$")
ROW_ID_RE = re.compile(r"^\|\s*(APP-\d{3})\s*\|")
REPO_LINK_RE = re.compile(r"https://github\.com/([A-Za-z0-9-]+)/([A-Za-z0-9_.-]+)")
DATE_RE = re.compile(r"20\d{2}-\d{2}-\d{2}")
SHA40_RE = re.compile(r"^[0-9a-f]{40}$")
SHA_HEX_RE = re.compile(r"^[0-9a-f]+$")

# 台帳レベルの件数依存表現（ポートフォリオ全体の件数を現在形で述べるもの）。
# 「公開21アプリ」「対象13 Repo」「整理候補7件」「Repo候補7件」等が対象。
# アイコン196件・テスト47件のような個別アプリ内部の数量は対象外。
COUNT_PATTERNS = [
    re.compile(r"\d+\s*アプリ"),
    re.compile(r"\d+\s*Repo"),
    re.compile(r"Repo[^\d]{0,4}\d+\s*件"),
    re.compile(r"整理候補\d+\s*件"),
    re.compile(r"対象\d+\s*Repo"),
]


class Finding:
    """1件の検査結果。level は 'ERROR' / 'WARNING' / 'PASS'。"""

    def __init__(self, level: str, check: str, message: str):
        self.level = level
        self.check = check
        self.message = message

    def __str__(self) -> str:
        return f"[{self.level}] {self.check}: {self.message}"


# ---------------------------------------------------------------------------
# 台帳のパース（collect_portfolio.py の parse_ledger と同じ約束）
# ---------------------------------------------------------------------------
def parse_ledger_sections(markdown: str) -> dict[str, list[dict]]:
    """節ごとに {節名: [{app_id, repo, line_no, row}]} を返す。

    節は "## A. " / "## B. " / "## C. " / "## D. " で区切る。
    行頭が "| APP-xxx |" の表行だけを対象にし、行中の言及は拾わない。
    """
    sections: dict[str, list[dict]] = {}
    current: str | None = None
    for line_no, line in enumerate(markdown.splitlines(), 1):
        if line.startswith("## "):
            current = line[3:4]  # "A" / "B" / "C" / "D" ...
            sections.setdefault(current, [])
            continue
        if current is None:
            continue
        match = ROW_ID_RE.match(line)
        if not match:
            continue
        parts = [x.strip() for x in line.split("|")[1:-1]]
        app_id = match.group(1)
        repo = None
        if len(parts) >= 4:
            repo_match = REPO_LINK_RE.search(parts[3])
            if repo_match:
                repo = f"{repo_match.group(1)}/{repo_match.group(2)}"
        sections[current].append(
            {"app_id": app_id, "repo": repo, "line_no": line_no, "row": line}
        )
    return sections


def parse_checkpoints(path: Path) -> tuple[dict | None, list[Finding]]:
    """checkpoints JSON を読む。読めなければ ERROR を返し、None を返す。"""
    findings: list[Finding] = []
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        return None, [Finding("ERROR", "json-read", f"{path} が読めない: {exc}")]
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return None, [
            Finding("ERROR", "json-parse", f"{path} が JSON として読めない: {exc}")
        ]
    if not isinstance(data, dict) or not isinstance(data.get("checkpoints"), list):
        return None, [
            Finding(
                "ERROR",
                "json-shape",
                f"{path} の構造が想定外: トップレベルは dict、"
                "'checkpoints' は list であること",
            )
        ]
    return data, findings


# ---------------------------------------------------------------------------
# 個別検査
# ---------------------------------------------------------------------------
def check_id_sets(ledger_a: list[dict], checkpoints: list[dict]) -> list[Finding]:
    findings: list[Finding] = []
    ledger_ids = [r["app_id"] for r in ledger_a]
    cp_ids = [c.get("app_id") for c in checkpoints if isinstance(c, dict)]

    dup_ledger = sorted({x for x in ledger_ids if ledger_ids.count(x) > 1})
    for app_id in dup_ledger:
        findings.append(
            Finding("ERROR", "duplicate-id", f"台帳A節に {app_id} が重複してある")
        )
    dup_cp = sorted({x for x in cp_ids if cp_ids.count(x) > 1})
    for app_id in dup_cp:
        findings.append(
            Finding("ERROR", "duplicate-id", f"checkpoints に {app_id} が重複してある")
        )

    ledger_set, cp_set = set(ledger_ids), set(cp_ids)
    for app_id in sorted(ledger_set - cp_set):
        findings.append(
            Finding(
                "ERROR",
                "id-set",
                f"{app_id} は台帳A節にあるが checkpoints にない（登録漏れ）",
            )
        )
    for app_id in sorted(cp_set - ledger_set):
        findings.append(
            Finding(
                "ERROR",
                "id-set",
                f"{app_id} は checkpoints にあるが台帳A節にない（台帳漏れ）",
            )
        )
    if not (ledger_set - cp_set) and not (cp_set - ledger_set):
        findings.append(
            Finding(
                "PASS",
                "id-set",
                f"台帳A節 {len(ledger_set)} 件と checkpoints {len(cp_set)} 件の"
                " APP-ID が一致",
            )
        )
    return findings


def check_repo_mapping(ledger_a: list[dict], checkpoints: list[dict]) -> list[Finding]:
    findings: list[Finding] = []
    ledger_repo = {r["app_id"]: r["repo"] for r in ledger_a}
    cp_repo: dict[str, str | None] = {}
    for entry in checkpoints:
        if not isinstance(entry, dict):
            findings.append(
                Finding("ERROR", "repo-map", "checkpoints に dict でない要素がある")
            )
            continue
        app_id = entry.get("app_id")
        if not isinstance(app_id, str) or not APP_ID_RE.match(app_id):
            findings.append(
                Finding(
                    "ERROR", "repo-map", f"app_id の形式が不正: {app_id!r}"
                )
            )
            continue
        cp_repo[app_id] = entry.get("repo")

    seen_repos: dict[str, str] = {}
    for app_id, repo in ledger_repo.items():
        if repo is None:
            findings.append(
                Finding(
                    "ERROR",
                    "repo-map",
                    f"{app_id} の台帳行に GitHub リポジトリのリンクがない",
                )
            )
            continue
        if repo in seen_repos:
            findings.append(
                Finding(
                    "ERROR",
                    "repo-map",
                    f"{repo} が {seen_repos[repo]} と {app_id} で重複している",
                )
            )
        seen_repos[repo] = app_id

    for app_id in sorted(set(ledger_repo) & set(cp_repo)):
        ledger_r, cp_r = ledger_repo[app_id], cp_repo[app_id]
        if cp_r is None:
            findings.append(
                Finding("ERROR", "repo-map", f"{app_id} の checkpoints に repo がない")
            )
        elif ledger_r is not None and ledger_r != cp_r:
            findings.append(
                Finding(
                    "ERROR",
                    "repo-map",
                    f"{app_id} の repo が不一致: 台帳={ledger_r} / "
                    f"checkpoints={cp_r}",
                )
            )
    if not [f for f in findings if f.level == "ERROR"]:
        findings.append(
            Finding("PASS", "repo-map", "ID と repo の対応が全件一致（重複なし）")
        )
    return findings


def check_anchor_fields(checkpoints: list[dict]) -> list[Finding]:
    findings: list[Finding] = []
    for entry in checkpoints:
        if not isinstance(entry, dict):
            continue
        app_id = entry.get("app_id", "?")
        kind = entry.get("anchor_kind")
        sha = entry.get("anchor_sha")

        if kind not in ("bootstrap", "reviewed"):
            findings.append(
                Finding(
                    "ERROR",
                    "anchor",
                    f"{app_id} の anchor_kind が不正: {kind!r}"
                    "（bootstrap / reviewed のいずれかであること）",
                )
            )
        # anchor_sha: 空欄・欠落は ERROR。形式不正も ERROR。
        # ただし 16進数で 40文字未満の短縮形だけは「曖昧だが読める」ため WARNING。
        if sha is None or (isinstance(sha, str) and sha.strip() == ""):
            findings.append(
                Finding("ERROR", "anchor", f"{app_id} の anchor_sha が空欄・欠落")
            )
        elif not isinstance(sha, str):
            findings.append(
                Finding("ERROR", "anchor", f"{app_id} の anchor_sha が文字列でない")
            )
        elif SHA40_RE.match(sha):
            pass  # 正常
        elif SHA_HEX_RE.match(sha.lower()) and len(sha) < 40:
            findings.append(
                Finding(
                    "WARNING",
                    "anchor",
                    f"{app_id} の anchor_sha が短縮形（{len(sha)}文字）:"
                    " 40文字の完全形が望ましい",
                )
            )
        else:
            findings.append(
                Finding(
                    "ERROR",
                    "anchor",
                    f"{app_id} の anchor_sha の形式が不正: {sha!r}",
                )
            )

        if kind == "reviewed":
            # PORTFOLIO_OPERATIONS.md「レビューを完了させる手順」4:
            # reviewed には reviewed_at（ISO8601・タイムゾーン付き）と
            # evidence_url（確認根拠となる公開 GitHub URL）を記録する。
            reviewed_at = entry.get("reviewed_at")
            evidence_url = entry.get("evidence_url")
            if not reviewed_at:
                findings.append(
                    Finding(
                        "ERROR",
                        "reviewed-evidence",
                        f"{app_id} は reviewed だが reviewed_at がない",
                    )
                )
            if not evidence_url:
                findings.append(
                    Finding(
                        "ERROR",
                        "reviewed-evidence",
                        f"{app_id} は reviewed だが evidence_url がない",
                    )
                )
            elif not str(evidence_url).startswith("https://github.com/"):
                findings.append(
                    Finding(
                        "WARNING",
                        "reviewed-evidence",
                        f"{app_id} の evidence_url が GitHub URL でない: "
                        f"{evidence_url}",
                    )
                )
        elif kind == "bootstrap":
            if not entry.get("observed_at"):
                findings.append(
                    Finding(
                        "WARNING",
                        "bootstrap-observed",
                        f"{app_id} は bootstrap だが observed_at がない"
                        "（初期観測時刻の記録が望ましい）",
                    )
                )
    reviewed = [c for c in checkpoints if isinstance(c, dict)
                and c.get("anchor_kind") == "reviewed"]
    if reviewed and not [f for f in findings if f.level == "ERROR"
                         and f.check == "reviewed-evidence"]:
        findings.append(
            Finding(
                "PASS",
                "reviewed-evidence",
                f"reviewed {len(reviewed)} 件すべてに reviewed_at と "
                "evidence_url がある",
            )
        )
    return findings


def check_numbering_gaps(
    ledger_a: list[dict], other_sections: dict[str, list[dict]]
) -> list[Finding]:
    """A節の採番の欠けを調べる。既知の欠番は WARNING、他節にある番号は説明済み。"""
    findings: list[Finding] = []
    nums = sorted({int(r["app_id"][4:]) for r in ledger_a})
    if not nums:
        return findings
    other_ids = set()
    for rows in other_sections.values():
        other_ids.update(r["app_id"] for r in rows)
    for n in range(nums[0], nums[-1] + 1):
        if n in nums:
            continue
        app_id = f"APP-{n:03d}"
        if n in KNOWN_GAPS:
            findings.append(
                Finding(
                    "WARNING",
                    "numbering-gap",
                    f"{app_id} は既知の欠番（029〜031。理由は未確認だが"
                    "再利用しない方針）。エラーではない",
                )
            )
        elif app_id in other_ids:
            findings.append(
                Finding(
                    "PASS",
                    "numbering-gap",
                    f"{app_id} は A節にないが他節（B/D節）にあり、説明済み",
                )
            )
        else:
            findings.append(
                Finding(
                    "WARNING",
                    "numbering-gap",
                    f"{app_id} は A節になく、他節にもない未説明の欠番候補"
                    "（意図的か登録漏れかは台帳から判別できない）",
                )
            )
    if not [f for f in findings if f.level == "WARNING"]:
        findings.append(
            Finding("PASS", "numbering-gap", "A節の採番に欠けはない")
        )
    return findings


def check_count_wording(ledger_a: list[dict]) -> list[Finding]:
    """現在形の記述に残る件数依存の表現を検出する（WARNING）。

    日付付き検証記録の中の数字は対象外とするため、各行の記述セルを
    「最初の日付より前（現在形の説明）」と「最初の日付以降（検証記録）」に
    分け、前者だけを検査する。
    """
    findings: list[Finding] = []
    for row in ledger_a:
        cells = [c.strip() for c in row["row"].split("|")[1:-1]]
        if len(cells) < 6:
            continue
        # 記述セル（概要・段階・確認済みの成果・次の作業）を連結
        desc = " ".join(cells[1:3] + cells[4:6])
        head = DATE_RE.split(desc)[0]  # 最初の日付より前だけが現在形の説明
        seen: set[str] = set()
        for pattern in COUNT_PATTERNS:
            for match in pattern.finditer(head):
                text = match.group(0)
                if text in seen:
                    continue
                seen.add(text)
                start = max(0, match.start() - 25)
                end = min(len(head), match.end() + 25)
                findings.append(
                    Finding(
                        "WARNING",
                        "count-wording",
                        f"{row['app_id']}（台帳 {row['line_no']}行目）: "
                        f"現在形の記述に件数依存の表現 {text!r} "
                        f"…{head[start:end]}…"
                        "（件数は日付付き検証記録の中だけに書くのが方針）",
                    )
                )
    if not findings:
        findings.append(
            Finding("PASS", "count-wording", "現在形の記述に件数依存の表現はない")
        )
    return findings


def check_future_dates(
    ledger_text: str, checkpoints: list[dict], today: date
) -> list[Finding]:
    """今日より後の日付文字列は WARNING に留める（異常と断定しない）。"""
    findings: list[Finding] = []
    seen: set[tuple[str, int]] = set()
    for line_no, line in enumerate(ledger_text.splitlines(), 1):
        for match in DATE_RE.finditer(line):
            text = match.group(0)
            try:
                found = date.fromisoformat(text)
            except ValueError:
                continue
            if found > today and (text, line_no) not in seen:
                seen.add((text, line_no))
                findings.append(
                    Finding(
                        "WARNING",
                        "future-date",
                        f"台帳 {line_no}行目に将来の日付 {text}（今日は {today}）"
                        "：期限日等の可能性があるため警告に留める",
                    )
                )
    for entry in checkpoints:
        if not isinstance(entry, dict):
            continue
        for field in ("observed_at", "reviewed_at"):
            value = entry.get(field)
            if isinstance(value, str):
                match = DATE_RE.search(value)
                if match:
                    try:
                        found = date.fromisoformat(match.group(0))
                    except ValueError:
                        continue
                    if found > today:
                        findings.append(
                            Finding(
                                "WARNING",
                                "future-date",
                                f"{entry.get('app_id')} の {field} が将来の日付: "
                                f"{value}",
                            )
                        )
    if not findings:
        findings.append(
            Finding("PASS", "future-date", f"今日（{today}）より後の日付はない")
        )
    return findings


# ---------------------------------------------------------------------------
# 実行
# ---------------------------------------------------------------------------
def run(ledger_path: Path, checkpoints_path: Path, today: date) -> tuple[list[Finding], int]:
    findings: list[Finding] = []
    try:
        ledger_text = ledger_path.read_text(encoding="utf-8")
    except OSError as exc:
        return [Finding("ERROR", "ledger-read", f"{ledger_path} が読めない: {exc}")], 1

    sections = parse_ledger_sections(ledger_text)
    ledger_a = sections.get("A", [])
    if not ledger_a:
        findings.append(
            Finding("ERROR", "ledger-parse", "台帳の A節に行が見つからない")
        )
        return findings, 1
    findings.append(
        Finding("PASS", "ledger-parse", f"台帳A節 {len(ledger_a)} 件を読み取った")
    )

    data, json_findings = parse_checkpoints(checkpoints_path)
    findings.extend(json_findings)
    if data is None:
        return findings, 1
    checkpoints = data["checkpoints"]

    other_sections = {k: v for k, v in sections.items() if k != "A"}
    findings.extend(check_id_sets(ledger_a, checkpoints))
    findings.extend(check_repo_mapping(ledger_a, checkpoints))
    findings.extend(check_anchor_fields(checkpoints))
    findings.extend(check_numbering_gaps(ledger_a, other_sections))
    findings.extend(check_count_wording(ledger_a))
    findings.extend(check_future_dates(ledger_text, checkpoints, today))

    errors = sum(1 for f in findings if f.level == "ERROR")
    return findings, (1 if errors else 0)


def build_panel_json(
    findings: list[Finding], checkpoints: list[dict]
) -> dict:
    """公開ダッシュボード向けの集計 JSON を組み立てる.

    collect_portfolio.py の出力（schema_version / classification /
    generated_at）と同じ流儀。含めるのは公開台帳と公開 checkpoints から
    導ける集計・警告文・reviewed の根拠 URL だけで、非公開情報は含まない。
    """
    errors = sum(1 for f in findings if f.level == "ERROR")
    warnings = sum(1 for f in findings if f.level == "WARNING")
    passes = sum(1 for f in findings if f.level == "PASS")

    warnings_by_check: dict[str, int] = {}
    checks: dict[str, dict[str, int]] = {}
    for f in findings:
        bucket = checks.setdefault(
            f.check, {"errors": 0, "warnings": 0, "passes": 0}
        )
        if f.level == "ERROR":
            bucket["errors"] += 1
        elif f.level == "WARNING":
            bucket["warnings"] += 1
            warnings_by_check[f.check] = warnings_by_check.get(f.check, 0) + 1
        else:
            bucket["passes"] += 1

    entries = [c for c in checkpoints if isinstance(c, dict)]
    reviewed_apps = [
        {
            "app_id": c.get("app_id"),
            "repo": c.get("repo"),
            "reviewed_at": c.get("reviewed_at"),
            "evidence_url": c.get("evidence_url"),
        }
        for c in entries
        if c.get("anchor_kind") == "reviewed"
    ]
    bootstrap = sum(1 for c in entries if c.get("anchor_kind") == "bootstrap")

    return {
        "schema_version": 1,
        "classification": "public_ledger_metadata_only",
        "generated_at": datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
        "summary": {"errors": errors, "warnings": warnings, "passes": passes},
        "warnings_by_check": [
            {"check": name, "count": count}
            for name, count in sorted(
                warnings_by_check.items(), key=lambda kv: (-kv[1], kv[0])
            )
        ],
        "checks": [
            {"check": name, **counts}
            for name, counts in sorted(checks.items())
        ],
        "warnings": [
            {"check": f.check, "message": f.message}
            for f in findings
            if f.level == "WARNING"
        ],
        "review": {
            "total": len(entries),
            "reviewed": len(reviewed_apps),
            "bootstrap": bootstrap,
            "reviewed_apps": reviewed_apps,
        },
        "known_gaps": [f"APP-{n:03d}" for n in sorted(KNOWN_GAPS)],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Session Deck 台帳・チェックポイント整合性検査（読み取り専用）"
    )
    parser.add_argument("ledger", type=Path, help="台帳 Markdown（docs/APP_PORTFOLIO.md）")
    parser.add_argument(
        "checkpoints", type=Path, help="チェックポイント JSON（docs/PORTFOLIO_REVIEW_CHECKPOINTS.json）"
    )
    parser.add_argument(
        "--today",
        default=None,
        help="将来日付の判定基準日（YYYY-MM-DD。既定は実行日の日付）",
    )
    parser.add_argument(
        "--json", action="store_true", help="結果を JSON でも出力する"
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="公開ダッシュボード向け集計 JSON の出力先（例: _site/data/consistency.json）",
    )
    args = parser.parse_args(argv)

    if args.today:
        try:
            today = date.fromisoformat(args.today)
        except ValueError:
            print(f"--today の形式が不正: {args.today!r}（YYYY-MM-DD）", file=sys.stderr)
            return 2
    else:
        today = date.today()

    findings, code = run(args.ledger, args.checkpoints, today)

    for finding in findings:
        print(finding)
    errors = sum(1 for f in findings if f.level == "ERROR")
    warnings = sum(1 for f in findings if f.level == "WARNING")
    passes = sum(1 for f in findings if f.level == "PASS")
    print(f"---\n結果: ERROR {errors}件 / WARNING {warnings}件 / PASS {passes}件")
    if errors:
        print("判定: 不整合あり（ERROR を解消すること）")
    elif warnings:
        print("判定: 確定エラーなし。WARNING は人が確認すること")
    else:
        print("判定: すべて PASS")
    if args.json_out is not None:
        data, _ = parse_checkpoints(args.checkpoints)
        checkpoints = data["checkpoints"] if data else []
        panel = build_panel_json(findings, checkpoints)
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps(panel, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"パネル用 JSON を書き出した: {args.json_out}")
    if args.json:
        print(json.dumps(
            {
                "errors": errors,
                "warnings": warnings,
                "passes": passes,
                "findings": [
                    {"level": f.level, "check": f.check, "message": f.message}
                    for f in findings
                ],
            },
            ensure_ascii=False,
            indent=2,
        ))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
