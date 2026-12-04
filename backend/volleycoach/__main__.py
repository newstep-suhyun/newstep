"""명령줄 실행: python -m volleycoach 영상.mp4 -o 결과폴더"""

import argparse
import sys

from .report import analyze_video

STATUS = {"good": "✅", "ok": "🟡", "improve": "🔴", "unknown": "⚪"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="배구 스파이크 영상 분석")
    ap.add_argument("video", help="분석할 영상 파일 (측면 촬영, 1인, 5~15초 권장)")
    ap.add_argument("-o", "--out", default="out", help="결과 폴더 (기본: out)")
    ap.add_argument("--coach", choices=["template", "claude", "none"], default="template",
                    help="코칭 문장 작성 방식: template(무료, 기본) / claude(AI, ANTHROPIC_API_KEY 필요) / none")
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
    print(f"\n결과 저장: {args.out}/report.json, 이미지 {len(r['images'])}장")
    if args.coach == "none":
        return 0
    from .feedback import save_feedback

    if args.coach == "claude":
        from .coach import CoachError, coach_feedback

        print("\nAI 코치가 피드백을 작성하는 중...")
        try:
            fb = coach_feedback(r, args.out)
        except CoachError as e:
            print(f"⚠  {e}")
            return 1
    else:
        from .template_coach import template_feedback

        fb = template_feedback(r)
    print_feedback(fb)
    print(f"\n코치 피드백 저장: {save_feedback(fb, args.out)}")
    return 0


def print_feedback(fb) -> None:
    print(f"\n===== 코치 피드백 =====\n{fb.summary}")
    print("\n[잘하고 있는 점]")
    for s in fb.strengths:
        print(f"  • {s.title}: {s.detail}")
    print("\n[개선할 점]")
    for k, imp in enumerate(fb.improvements, 1):
        tag = " (참고용)" if imp.confidence == "low" else ""
        print(f"  {k}. {imp.title}{tag}\n     문제: {imp.problem}\n     왜 중요: {imp.why_it_matters}")
        print(f"     고치는 법: {imp.how_to_fix}")
        d = imp.drill
        print(f"     드릴 – {d.name} ({d.dose})")
        for st in d.steps:
            print(f"       - {st}")
        print(f"       영상 검색: https://www.youtube.com/results?search_query={d.youtube_search.replace(' ', '+')}")
    print(f"\n[다음 연습 집중 포인트] {fb.focus_next_session}")
    for t in fb.filming_tips:
        print(f"  📷 {t}")


if __name__ == "__main__":
    sys.exit(main())
