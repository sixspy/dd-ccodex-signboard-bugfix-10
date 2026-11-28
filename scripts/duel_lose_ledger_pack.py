# -*- coding: utf-8 -*-
"""对打命令行：抽「发布抢败记账互斥」三条修链红测逐份打红/验绿。

用法：
  python scripts/duel_lose_ledger_pack.py --expect-red   # 修前：三红须齐，缺一拒收
  python scripts/duel_lose_ledger_pack.py                # 修后：三份须全绿

三份红测各打一处：
  1) tests/bug_lose_led_red.py    甲：抢败必有败方账、禁成功句、正式零增、同事务
  2) tests/bug_lose_ok_fake.py    乙：空败方账不得冒充已复核假绿（异服务）
  3) tests/bug_lose_race.py       争用：两路并发只许一人成功、败方记账

修链三红未齐拒收：--expect-red 下任一文件未红即退出 1。
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKS = [
    ("甲-抢败记账", ROOT / "tests" / "bug_lose_led_red.py"),
    ("乙-假绿台账", ROOT / "tests" / "bug_lose_ok_fake.py"),
    ("争用-互斥", ROOT / "tests" / "bug_lose_race.py"),
]


def run_pack(path: Path) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-q", "--no-header"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        env={**__import__("os").environ, "PYTHONPATH": str(ROOT / "backend")},
    )
    tail = (proc.stdout or "").strip().splitlines()
    summary = tail[-1] if tail else (proc.stderr or "").strip().splitlines()[-1:]
    return proc.returncode, summary if isinstance(summary, str) else " ".join(summary)


def main() -> int:
    parser = argparse.ArgumentParser(description="发布抢败记账互斥对打包")
    parser.add_argument(
        "--expect-red",
        action="store_true",
        help="修前模式：三份红测须全红，缺一拒收（退出 1）",
    )
    args = parser.parse_args()

    results = []
    for label, path in PACKS:
        code, summary = run_pack(path)
        is_red = code != 0
        results.append((label, path.name, is_red, summary))
        mark = "红" if is_red else "绿"
        print(f"[{mark}] {label:<10} {path.name:<24} {summary}")

    if args.expect_red:
        missing = [name for label, name, is_red, _ in results if not is_red]
        if missing:
            print(f"修链三红未齐，拒收：{', '.join(missing)}")
            return 1
        print("三红齐，准予进入修链。")
        return 0

    green = [name for label, name, is_red, _ in results if not is_red]
    if len(green) != len(PACKS):
        bad = [name for label, name, is_red, _ in results if is_red]
        print(f"修链未收束：{', '.join(bad)} 仍红，拒收。")
        return 1
    print("三份全绿，修链收束。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
