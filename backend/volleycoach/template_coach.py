"""무료 템플릿 코치: 측정 리포트를 코칭 문장으로 바꾼다 (AI·네트워크·비용 없음).

AI 코치(coach.py)와 같은 CoachFeedback 형식을 반환하므로 나중에 바꿔 끼울 수 있다.
같은 영상이면 항상 같은 문장이 나오도록, 측정값으로 만든 시드로 표현을 고른다.
"""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass, field

from .feedback import CoachFeedback, Drill, Improvement, Strength


@dataclass
class Advice:
    title: str                      # 개선점 제목
    cues: list[str]                 # 동작 중 떠올릴 한 줄 큐 (여러 표현)
    why: str                        # 왜 중요한지
    drill: Drill
    strength_title: str             # 잘했을 때 제목
    praise: list[str] = field(default_factory=list)   # 잘했을 때 덧붙일 말


def _drill(name, steps, dose, search):
    return Drill(name=name, steps=steps, dose=dose, youtube_search=search)


# 측정 항목별 코칭 문장·드릴 라이브러리
LIBRARY: dict[str, Advice] = {
    "knee_load": Advice(
        title="도약 전 무릎·엉덩이로 힘 모으기",
        cues=["마지막 두 스텝에서 엉덩이를 뒤로, 무릎은 의자에 앉듯이",
              "'쿵-쿵' 마지막 두 발에 체중을 싣고 낮게",
              "뛰기 직전 무릎을 90~120°까지 접기"],
        why="무릎과 엉덩이를 충분히 굽혀야 다리 근육이 늘어났다가 튕기듯 펴지면서 높이 뜹니다. "
            "너무 깊게 앉으면 오히려 도약이 느려집니다.",
        drill=_drill("스텝-스톱 스쿼트 점프",
                     ["도움닫기 마지막 두 스텝만 밟고 멈춘다",
                      "멈출 때 엉덩이를 뒤로 빼며 무릎을 90~120°로 굽힌다",
                      "팔을 뒤로 젖혔다가 앞·위로 휘두르며 수직으로 뛴다",
                      "착지 후 자세를 2초 유지한다"],
                     "3세트 × 8회", "배구 스파이크 도움닫기 마지막 스텝 연습"),
        strength_title="도약 전 힘 모으기",
        praise=["이 준비 자세가 높은 점프의 바탕이 됩니다."],
    ),
    "arm_backswing": Advice(
        title="도약 전 두 팔 백스윙",
        cues=["마지막 스텝에서 두 팔을 엉덩이 뒤로 길게",
              "팔을 뒤로 '쭉' 했다가 위로 '휙'",
              "팔 스윙과 점프를 한 박자에"],
        why="두 팔을 뒤로 젖혔다가 힘차게 올리면 그 반동만으로도 점프 높이가 눈에 띄게 올라갑니다.",
        drill=_drill("팔 스윙 제자리 점프",
                     ["두 발을 어깨너비로 서고 무릎을 살짝 굽힌다",
                      "두 팔을 엉덩이 뒤로 최대한 뻗는다",
                      "팔을 앞·위로 휘두르는 순간 뛰어오른다",
                      "팔 없이 한 번, 팔 써서 한 번 번갈아 높이 차이를 느낀다"],
                     "3세트 × 10회", "배구 스파이크 팔 스윙 점프 연습"),
        strength_title="팔 반동 활용",
        praise=["이 반동이 그대로 점프 높이로 이어집니다."],
    ),
    "jump_height": Advice(
        title="점프 높이 키우기",
        cues=["마지막 스텝은 길고 빠르게",
              "위로 뛴다는 생각, 앞으로 날아가지 않기",
              "팔 스윙과 무릎 펴기를 동시에"],
        why="점프가 높을수록 블로킹 위에서 칠 수 있고 공격 각도가 넓어집니다.",
        drill=_drill("박스 점프 + 스쿼트 점프",
                     ["무릎 높이 정도의 안전한 상자나 계단 앞에 선다",
                      "팔 스윙과 함께 두 발로 뛰어 올라가 부드럽게 착지한다",
                      "내려와서 제자리 스쿼트 점프를 3회 이어서 한다"],
                     "주 2~3회, 3세트 × 6회", "배구 점프력 향상 운동 박스 점프"),
        strength_title="점프 높이",
        praise=["높은 점프는 블로킹을 넘는 큰 무기입니다."],
    ),
    "elbow_cocking": Advice(
        title="스윙 전 '활 당기기' 자세",
        cues=["때리는 팔꿈치를 귀 높이보다 위로",
              "활시위 당기듯 팔꿈치를 뒤로, 반대 손은 공을 가리키기",
              "팔꿈치 먼저 올리고 손은 머리 뒤로"],
        why="팔꿈치를 높이 끌어올린 뒤 휘둘러야 스윙이 빨라지고, 어깨 부담도 줄어듭니다.",
        drill=_drill("활 당기기 자세 멈추기",
                     ["거울 앞에 옆으로 선다",
                      "반대 손은 앞 위로 뻗어 공을 가리킨다",
                      "때리는 팔꿈치를 귀보다 높게 뒤로 당기고 손은 머리 뒤에 둔다",
                      "3초 멈춘 뒤 팔꿈치부터 앞으로 끌어 천천히 스윙한다"],
                     "2세트 × 15회", "배구 스파이크 팔 스윙 활 당기기 자세"),
        strength_title="활 당기기 자세",
        praise=["빠른 스윙과 어깨 보호에 모두 도움이 되는 자세입니다."],
    ),
    "elbow_contact": Advice(
        title="타점에서 팔 끝까지 펴기",
        cues=["팔을 쭉 펴서 가장 높은 곳에서",
              "공을 '잡으러' 팔을 끝까지 뻗기",
              "팔꿈치는 펴고 손목 스냅만"],
        why="팔이 굽은 채 치면 타점이 한 뼘 이상 낮아지고 공에 힘이 덜 실립니다.",
        drill=_drill("벽 때리기 (팔 펴고 스냅)",
                     ["벽에서 2~3m 떨어져 선다",
                      "공을 머리 앞 위로 토스한다",
                      "팔을 끝까지 편 상태에서 손바닥으로 공 윗부분을 때려 바닥→벽으로 튕기게 한다",
                      "튕겨 나온 공을 다시 연속으로 때린다"],
                     "3세트 × 20회", "배구 벽 때리기 스파이크 연습"),
        strength_title="높은 타점",
        praise=["지금처럼 가장 높은 곳에서 치는 습관을 유지하세요."],
    ),
    "arm_reach": Advice(
        title="공을 머리 앞 위에서 치기",
        cues=["공이 때리는 어깨 앞 위에 오도록 자리 잡기",
              "팔은 귀 옆으로, 몸 옆으로 벌어지지 않게",
              "공보다 먼저 가지 말고 공 뒤에서 뛰기"],
        why="공이 몸 옆이나 뒤에 있으면 팔이 기울어 타점이 낮아지고 방향 조절도 어려워집니다.",
        drill=_drill("토스 맞춰 위치 잡기",
                     ["동료가 높은 토스를 올려 준다",
                      "치지 말고 도움닫기 후 공을 두 손으로 머리 앞 위에서 잡는다",
                      "공이 때리는 쪽 어깨 앞에 왔는지 동료가 확인한다",
                      "잘 맞으면 그때부터 실제로 때린다"],
                     "2세트 × 10회", "배구 스파이크 타점 위치 도움닫기 타이밍"),
        strength_title="타점 위치",
        praise=["도움닫기 위치를 공에 잘 맞추고 있다는 뜻입니다."],
    ),
    "contact_timing": Advice(
        title="점프 최고점에서 때리기",
        cues=["토스가 꼭대기에 올 때 출발",
              "'올라가서-멈춘 순간' 때리기",
              "서두르지 말고 공을 기다렸다가"],
        why="최고점에서 쳐야 가장 높은 타점과 강한 스윙을 동시에 얻습니다.",
        drill=_drill("셀프 토스 타이밍 잡기",
                     ["공을 직접 높이 토스한다",
                      "공이 꼭대기에 닿는 순간 도움닫기를 시작한다",
                      "점프 최고점에서 공을 두 손으로 잡는다",
                      "타이밍이 맞으면 잡는 대신 때린다"],
                     "3세트 × 8회", "배구 스파이크 타이밍 도움닫기 출발 시점"),
        strength_title="타점 타이밍",
        praise=["토스를 보는 눈과 출발 타이밍이 좋습니다."],
    ),
    "landing_knee": Advice(
        title="부드러운 두 발 착지",
        cues=["두 발로, 발 앞쪽부터, 무릎 굽혀 '사뿐히'",
              "착지 소리를 작게",
              "내려올 때 무릎과 엉덩이를 함께 접기"],
        why="무릎을 편 채 착지하면 충격이 무릎과 발목에 그대로 전해져 부상 위험이 커집니다.",
        drill=_drill("조용한 착지 연습",
                     ["낮은 상자나 계단(20~30cm) 위에 선다",
                      "두 발로 동시에 내려오며 발 앞쪽부터 닿는다",
                      "무릎과 엉덩이를 굽혀 2초 멈추고 무릎이 안쪽으로 모이지 않는지 확인한다",
                      "익숙해지면 제자리 점프 후 같은 착지를 한다"],
                     "2세트 × 10회", "배구 점프 착지 부상 예방 연습"),
        strength_title="안전한 착지",
        praise=["오래 운동하려면 가장 중요한 습관입니다."],
    ),
}


# ---------- 서브 ----------
LIBRARY.update({
    "serve_toss_arm": Advice(
        title="팔을 펴서 일정하게 토스하기",
        cues=["토스는 던지지 말고 팔을 편 채 '들어 올리기'",
              "공이 손을 떠날 때 손바닥은 하늘로",
              "토스한 팔은 공을 가리킨 채 잠깐 멈추기"],
        why="서브 실수의 대부분은 토스에서 시작합니다. 팔을 편 채 어깨로 들어 올려야 공이 매번 같은 높이·위치로 갑니다.",
        drill=_drill("토스만 10번 연속",
                     ["서브 자세로 서서 때리지 않고 토스만 한다",
                      "팔을 편 채 들어 올려, 공이 때리는 어깨 앞 위로 가게 한다",
                      "공이 떨어지면 앞발 앞(한 뼘)에 떨어지는지 본다",
                      "10번 중 8번 이상 같은 곳에 떨어지면 때리기로 넘어간다"],
                     "3세트 × 10회", "배구 서브 토스 연습 방법"),
        strength_title="일정한 토스 동작",
        praise=["좋은 서브는 좋은 토스에서 나옵니다."],
    ),
    "serve_elbow_cocking": Advice(
        title="백스윙 때 팔꿈치 높이 들기",
        cues=["토스와 동시에 때리는 팔꿈치를 귀 높이로",
              "활 당기듯 팔꿈치를 뒤로, 손은 머리 옆에",
              "팔꿈치가 어깨 아래로 처지지 않게"],
        why="팔꿈치가 처지면 공을 아래에서 밀어 치게 되어 서브가 뜨고 힘이 실리지 않습니다.",
        drill=_drill("벽 보고 백스윙 멈추기",
                     ["벽을 보고 서브 자세로 선다",
                      "토스하는 팔을 위로 뻗고, 때리는 팔꿈치를 귀 높이로 뒤로 당긴다",
                      "3초 멈춰 팔꿈치가 어깨보다 높은지 확인한다",
                      "그 자세에서 공을 벽에 가볍게 쳐 본다"],
                     "2세트 × 12회", "배구 서브 팔 스윙 백스윙 자세"),
        strength_title="높은 백스윙",
        praise=["빠르고 강한 스윙의 출발점입니다."],
    ),
    "serve_elbow_contact": Advice(
        title="팔을 쭉 펴서 높은 타점",
        cues=["팔을 끝까지 펴서 가장 높은 곳에서",
              "손바닥 아랫부분으로 공 가운데를 '탁'",
              "공을 기다리지 말고 올라가서 맞히기"],
        why="팔이 굽은 채 치면 타점이 낮아져 네트에 걸리기 쉽고, 공에 힘이 제대로 전해지지 않습니다.",
        drill=_drill("한 손 벽 서브",
                     ["벽에서 4~5m 떨어져 선다",
                      "토스 후 팔을 끝까지 펴서 손바닥으로 공 가운데를 맞힌다",
                      "벽의 같은 높이(네트 높이보다 위)에 맞도록 반복한다"],
                     "3세트 × 15회", "배구 플로터 서브 타점 연습"),
        strength_title="높은 타점",
        praise=["높은 타점은 서브를 네트 위로 낮고 빠르게 보내는 비결입니다."],
    ),
    "serve_arm_reach": Advice(
        title="머리 앞 위에서 공 맞히기",
        cues=["토스는 때리는 어깨 앞 위로",
              "공이 떨어질 때까지 기다리지 않기",
              "팔은 귀 옆으로 곧게"],
        why="공이 몸 옆이나 뒤로 가면 팔이 기울어 타점이 낮아지고, 서브 방향이 매번 달라집니다.",
        drill=_drill("토스 위치 표시 연습",
                     ["앞발 앞 한 뼘 위치에 테이프나 수건을 놓는다",
                      "토스한 공이 그 표시 위로 떨어지도록 토스만 반복한다",
                      "잘 되면 같은 토스에서 팔을 편 채 때린다"],
                     "3세트 × 10회", "배구 서브 토스 위치 타점"),
        strength_title="좋은 타점 위치",
        praise=["토스 위치가 안정적이라는 뜻입니다."],
    ),
    "serve_body_lean": Advice(
        title="타점에서 몸을 공 뒤에, 체중은 앞으로",
        cues=["때리는 순간 배꼽이 네트 쪽으로",
              "상체를 뒤로 젖히지 말고 공 뒤에서",
              "앞발로 체중을 옮기며 맞히기"],
        why="상체가 뒤로 젖혀지면 공을 아래에서 퍼 올리게 되어 서브가 길게 나가고, 너무 숙이면 네트에 걸립니다.",
        drill=_drill("스텝-히트 서브",
                     ["뒷발에 체중을 두고 선다",
                      "토스와 함께 앞발을 한 걸음 내딛는다",
                      "앞발이 땅에 닿는 순간 체중을 앞으로 실으며 때린다",
                      "때린 뒤 뒷발이 따라 나오는지 확인한다"],
                     "3세트 × 10회", "배구 서브 체중 이동 스텝"),
        strength_title="안정된 타점 자세",
        praise=["공을 앞으로 곧게 보내기 좋은 자세입니다."],
    ),
    "serve_weight_shift": Advice(
        title="체중을 앞으로 옮기며 치기",
        cues=["토스와 함께 앞발 한 걸음",
              "뒷발 → 앞발로 체중 넘기며 '탁'",
              "팔이 아니라 몸으로 밀어 치기"],
        why="체중을 앞으로 실어야 팔 힘을 덜 쓰고도 서브가 멀리, 낮고 빠르게 날아갑니다.",
        drill=_drill("한 걸음 서브",
                     ["엔드라인 뒤 한 걸음 떨어져 선다",
                      "토스와 동시에 앞발을 내딛는다",
                      "앞발에 체중이 실리는 순간 때린다",
                      "서브 거리가 늘어나는지 확인한다"],
                     "3세트 × 10회", "배구 플로터 서브 체중 이동"),
        strength_title="체중 이동",
        praise=["힘들이지 않고 멀리 보내는 비결입니다."],
    ),
    "serve_float_stop": Advice(
        title="플로터는 짧게 끊어 치기",
        cues=["맞히는 순간 손바닥 단단히, '탁' 멈추기",
              "팔을 아래로 휘두르지 말고 앞으로만 살짝",
              "공에 회전이 걸리지 않게 가운데를 정확히"],
        why="플로터 서브는 회전이 없어야 공이 흔들리며 받기 어려워집니다. 팔을 크게 휘두르면 회전이 걸립니다.",
        drill=_drill("무회전 확인 서브",
                     ["공의 상표나 무늬가 잘 보이게 쥔다",
                      "손바닥 아랫부분으로 공 가운데를 맞히고 팔을 바로 멈춘다",
                      "날아가는 공의 무늬가 돌지 않는지 동료가 확인한다"],
                     "3세트 × 10회", "배구 플로터 서브 무회전 치는 법"),
        strength_title="플로터 끊어 치기",
        praise=["흔들리는 플로터 서브의 핵심 동작입니다."],
    ),
    "serve_jump_height": Advice(
        title="점프 서브 점프 높이 키우기",
        cues=["토스를 높고 앞으로, 따라가서 위로 뛰기",
              "마지막 두 스텝은 빠르고 낮게",
              "팔 스윙과 점프를 한 박자에"],
        why="높이 뛸수록 네트 위에서 내려꽂는 각도가 생겨 강한 서브를 넣을 수 있습니다.",
        drill=_drill("토스 따라가기 점프",
                     ["엔드라인 3~4m 뒤에서 높고 앞으로 토스한다",
                      "스파이크처럼 3~4스텝 도움닫기로 따라간다",
                      "때리지 말고 점프 최고점에서 두 손으로 공을 잡는다"],
                     "3세트 × 8회", "배구 점프 서브 토스 도움닫기"),
        strength_title="점프 높이",
        praise=["높은 점프는 강한 점프 서브의 바탕입니다."],
    ),
    "serve_contact_timing": Advice(
        title="점프 최고점에서 때리기",
        cues=["토스 높이를 매번 같게",
              "공이 꼭대기에서 내려올 때 출발",
              "'올라가서-멈춘 순간' 때리기"],
        why="최고점에서 쳐야 높은 타점과 강한 스윙을 함께 얻고, 서브가 네트에 덜 걸립니다.",
        drill=_drill("토스-출발 타이밍 맞추기",
                     ["같은 높이로 토스만 10번 해서 높이를 맞춘다",
                      "토스가 꼭대기에 닿는 순간 출발 신호를 스스로 외친다",
                      "점프 최고점에서 공을 잡아 타이밍을 확인한다"],
                     "3세트 × 8회", "배구 점프 서브 타이밍"),
        strength_title="타점 타이밍",
        praise=["토스와 도움닫기가 잘 맞고 있습니다."],
    ),
    "serve_landing_knee": Advice(
        title="점프 서브 뒤 부드러운 착지",
        cues=["코트 안으로 두 발, 무릎 굽혀 '사뿐히'",
              "발 앞쪽부터 닿기",
              "착지 후 바로 수비 자세로"],
        why="무릎을 편 채 착지하면 충격이 무릎과 발목에 그대로 전해져 부상 위험이 커집니다.",
        drill=_drill("조용한 착지 연습",
                     ["낮은 상자(20~30cm) 위에서 두 발로 내려온다",
                      "발 앞쪽부터 닿으며 무릎과 엉덩이를 굽혀 2초 멈춘다",
                      "익숙해지면 점프 서브 동작 뒤 같은 착지를 한다"],
                     "2세트 × 10회", "배구 점프 착지 부상 예방 연습"),
        strength_title="안전한 착지",
        praise=["오래 운동하려면 가장 중요한 습관입니다."],
    ),
})

DIRECTIONAL_CUES = {
    ("knee_load", "deep"): ["너무 깊게 앉지 말고 무릎 90~120°에서 바로 튕기기"],
    ("contact_timing", "early"): ["도움닫기 출발을 반 박자 늦게"],
    ("contact_timing", "late"): ["도움닫기 출발을 반 박자 빠르게"],
    ("serve_contact_timing", "early"): ["토스를 조금 더 높게, 출발은 반 박자 늦게"],
    ("serve_contact_timing", "late"): ["공이 꼭대기에 닿기 전에 출발"],
    ("serve_body_lean", "back"): ["상체를 뒤로 젖히지 말고 공 뒤에서 앞으로"],
    ("serve_body_lean", "forward"): ["너무 숙이지 말고 가슴을 펴고 높은 곳에서"],
}

SUMMARY_OPEN = [
    "{good}개 항목이 잘 되고 있습니다.",
    "측정한 {total}개 항목 중 {good}개가 좋은 수준입니다.",
    "좋은 점이 {good}가지 보입니다.",
]
SUMMARY_FIX = [
    "지금 가장 먼저 다듬을 부분은 '{title}'입니다.",
    "다음 단계로 가려면 '{title}'에 집중해 보세요.",
    "'{title}'만 고쳐도 {skill}가 한층 좋아질 거예요.",
]
SUMMARY_ALL_GOOD = [
    "큰 문제 없이 안정적인 {skill}입니다. 지금 동작을 유지하면서 반복 횟수를 늘려 보세요.",
    "전체적으로 기본기가 잘 잡힌 {skill}입니다. 지금 감각을 꾸준히 반복하는 게 좋습니다.",
]
FOCUS = [
    "다음 연습에서는 '{cue}' 한 가지만 생각하며 10번 이상 반복해 보세요.",
    "다음 연습 목표: 매번 '{cue}'. 다른 건 잠시 잊어도 괜찮습니다.",
]


def _seed(report: dict) -> int:
    key = json.dumps([(m["key"], m["value"]) for m in report.get("metrics", [])], sort_keys=True)
    return int(hashlib.sha256(key.encode()).hexdigest()[:8], 16)


def _direction(m: dict) -> str | None:
    if m["key"] == "knee_load" and m["value"] is not None and m["value"] < 90:
        return "deep"
    if m["key"] in ("contact_timing", "serve_contact_timing") and m["value"] is not None:
        return "early" if m["value"] < 0 else "late"
    if m["key"] == "serve_body_lean" and m["value"] is not None:
        return "back" if m["value"] < 0 else "forward"
    return None


def _order(m: dict) -> tuple:
    injury_first = 0 if (m["key"] in ("landing_knee", "serve_landing_knee") and m["confidence"] == "high") else 1
    return (m["confidence"] == "low", m["status"] != "improve", injury_first, m.get("priority", 5))


def template_feedback(report: dict, max_improvements: int = 3) -> CoachFeedback:
    rng = random.Random(_seed(report))
    skill = report.get("skill_name") or "스파이크"
    metrics = [m for m in report.get("metrics", []) if m["key"] in LIBRARY]

    strengths = []
    for m in metrics:
        if m["status"] != "good":
            continue
        adv = LIBRARY[m["key"]]
        detail = m["feedback"] + (" " + rng.choice(adv.praise) if adv.praise else "")
        if m["confidence"] == "low":
            detail += " (촬영 각도 때문에 참고용)"
        strengths.append(Strength(title=adv.strength_title, detail=detail))

    improvements = []
    for m in sorted((m for m in metrics if m["status"] in ("improve", "ok")), key=_order)[:max_improvements]:
        adv = LIBRARY[m["key"]]
        cues = DIRECTIONAL_CUES.get((m["key"], _direction(m))) or adv.cues
        problem = m["feedback"]
        if m["confidence"] == "low":
            problem = problem + " (촬영 각도 때문에 참고용)"
        improvements.append(Improvement(
            title=adv.title, problem=problem, why_it_matters=adv.why, how_to_fix=rng.choice(cues),
            drill=adv.drill, related_metric=m["key"], confidence=m["confidence"],
        ))

    total = sum(m["status"] != "unknown" for m in metrics)
    if improvements and improvements[0].confidence == "low":
        # 확실한 지적이 없으면 단정하지 않는다
        summary = (rng.choice(SUMMARY_OPEN).format(good=len(strengths), total=total) + " 다만 " if strengths else "") + \
            "측면 영상이 아니라서 고칠 점을 확실히 고르기 어렵습니다. 아래 개선점은 참고로 보고, " \
            "옆에서 찍은 영상으로 다시 확인해 보세요."
        focus = f"옆에서 찍은 영상으로 다시 분석해 보세요. 그 전에 연습한다면 '{improvements[0].how_to_fix}'를 의식해 보세요."
    elif improvements:
        summary = rng.choice(SUMMARY_OPEN).format(good=len(strengths), total=total) if strengths else ""
        summary = (summary + " " + rng.choice(SUMMARY_FIX).format(title=improvements[0].title, skill=skill)).strip()
        focus = rng.choice(FOCUS).format(cue=improvements[0].how_to_fix)
    else:
        summary = rng.choice(SUMMARY_ALL_GOOD).format(skill=skill)
        focus = ("지금 동작을 유지하면서 코트의 여러 곳(왼쪽·가운데·오른쪽 뒤)을 노려 같은 자세가 나오는지 연습해 보세요."
                 if report.get("skill") == "serve" else
                 "지금 동작을 유지하면서 다양한 토스 높이와 위치에서 같은 자세가 나오는지 연습해 보세요.")
    if report.get("view", "side") != "side" and "측면" not in summary:
        summary += " 이번 영상은 측면이 아닌 방향에서 찍혀 일부 판단은 참고용입니다."

    tips = []
    if report.get("view", "side") != "side":
        tips.append("선수 옆쪽(서브는 엔드라인과 나란히, 공격은 네트와 나란히) 5~10m 떨어진 곳에서 찍으면 "
                    "각도를 정확히 잴 수 있습니다.")
    if report.get("video", {}).get("detection_rate", 1) < 0.6:
        tips.append("선수 전신(발 포함)이 화면에 크게 나오도록 찍어 주세요.")
    if any(m["key"] == "jump_height" and m["status"] == "unknown" for m in report.get("metrics", [])):
        tips.append("카메라를 고정하고, 선수가 화면 안쪽이 아니라 옆으로 지나가도록 찍으면 점프 높이를 잴 수 있습니다.")
    has_landing = any(p.get("key") == "landing" for p in report.get("phase_order") or [{"key": "landing"}])
    if has_landing and report.get("phases", {}).get("landing", {}).get("frame") is None:
        tips.append("착지까지 영상에 담아 주세요.")

    return CoachFeedback(summary=summary, strengths=strengths, improvements=improvements,
                         focus_next_session=focus, filming_tips=tips)
