"""명령줄 실행: python -m volleycoach 영상.mp4 -o 결과폴더"""

import argparse
import sys

from .report import analyze_video

STATUS = {"good": "✅", "ok": "🟡", "improve": "🔴", "unknown": "⚪"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="배구 스파이크 영상 분석")
    ap.add_argument("video", help="분석할 영상 파일 (측면 촬영, 1인, 5~15초 권장)")
    ap.add_argument("-o", "--out", default="out", help="결과 폴더 (기본: out)")
    args = ap.parse_args(argv)

    r = analyze_video(args.video, args.out)
    print(f"\n스파이크 분석 — 때리는 팔: {'오른팔' if r['hitting_arm'] == 'right' else '왼팔'}")
    for w in r["warnings"]:
        print(f"⚠  {w}")
    print("\n[측정값]")
    for m in r["metrics"]:
        val = "-" if m["value"] is None else m["value"]
        low = "  ※참고용" if m["confidence"] == "low" else ""
        print(f"  {STATUS[m['status']]} {m['name']}: {val} {m['unit']}  (권장 {m['reference']}){low}")
    print("\n[잘하고 있는 점]")
    for s in r["strengths"] or ["(아직 없음)"]:
        print(f"  • {s}")
    print("\n[개선할 점]")
    for k, imp in enumerate(r["improvements"], 1):
        print(f"  {k}. {imp['issue']}\n     → {imp['how']}")
    print(f"\n결과 저장: {args.out}/report.json, 이미지 {len(r['images'])}장")
    return 0


if __name__ == "__main__":
    sys.exit(main())
