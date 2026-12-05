"""무료 템플릿 코치: 측정 리포트를 코칭 문장으로 바꾼다 (AI·네트워크·비용 없음).

AI 코치(coach.py)와 같은 CoachFeedback 형식을 반환하므로 나중에 바꿔 끼울 수 있다.
같은 영상이면 항상 같은 문장이 나오도록, 측정값으로 만든 시드로 표현을 고른다.
"""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import dataclass, field

from .diagnosis import cause_for, diagnose, video_links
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

# ---------- 리시브·디그 ----------
LIBRARY.update({
    "receive_ready_knee": Advice(
        title="낮고 가벼운 준비 자세",
        cues=["무릎 살짝 굽히고 발 앞쪽에 체중",
              "발은 어깨너비보다 조금 넓게, 뒤꿈치 살짝 들기",
              "공이 오기 전부터 '언제든 출발' 자세"],
        why="준비 자세가 높으면 공이 왔을 때 첫발이 늦고, 너무 낮으면 오히려 움직이기 어렵습니다.",
        drill=_drill("준비 자세 → 사이드 스텝",
                     ["무릎을 가볍게 굽힌 준비 자세로 선다",
                      "코치나 동료가 가리키는 방향(왼쪽·오른쪽·앞)으로 두 스텝 이동한다",
                      "멈출 때 다시 같은 높이의 준비 자세를 만든다",
                      "머리 높이가 오르내리지 않게 한다"],
                     "3세트 × 30초", "배구 리시브 준비 자세 풋워크"),
        strength_title="준비 자세",
        praise=["좋은 리시브는 좋은 준비 자세에서 시작합니다."],
    ),
    "receive_contact_knee": Advice(
        title="몸을 낮춰 공 밑으로 들어가기",
        cues=["팔보다 발이 먼저, 공 밑으로",
              "무릎 굽혀 공보다 몸을 낮게",
              "엉덩이를 뒤로 빼고 앉듯이 받기"],
        why="몸이 높은 채 팔만 내밀면 공이 팔에 튕겨 원하는 곳으로 가지 않습니다. 발로 먼저 공 밑에 들어가야 합니다.",
        drill=_drill("벽 앞 낮은 자세 패스",
                     ["벽에서 2m 떨어져 무릎을 굽혀 앉듯이 선다",
                      "공을 벽에 언더핸드로 보내고, 돌아오는 공을 같은 낮은 자세로 계속 받는다",
                      "자세가 올라오면 멈추고 다시 낮춘다"],
                     "3세트 × 20회", "배구 언더핸드 패스 낮은 자세 연습"),
        strength_title="낮은 자세로 받기",
        praise=["공 밑으로 들어가는 습관이 잘 잡혀 있습니다."],
    ),
    "receive_platform": Advice(
        title="두 팔을 쭉 펴서 평평한 면 만들기",
        cues=["엄지 나란히, 팔꿈치는 안으로 모아 쭉",
              "팔은 하나의 판자처럼",
              "손목 위 팔뚝 넓은 면에 맞히기"],
        why="팔꿈치가 굽으면 공이 맞는 면이 울퉁불퉁해져 공이 어디로 갈지 알 수 없습니다.",
        drill=_drill("플랫폼 고정 혼자 패스",
                     ["두 손을 포개고 팔꿈치를 펴서 팔 사이를 붙인다",
                      "공을 머리 높이로 혼자 계속 띄워 받는다",
                      "팔꿈치가 굽으면 처음부터 다시 센다"],
                     "3세트 × 연속 20회", "배구 언더핸드 패스 플랫폼 만들기"),
        strength_title="평평한 플랫폼",
        praise=["공을 일정한 방향으로 보내는 핵심 자세입니다."],
    ),
    "receive_hands": Advice(
        title="두 손을 끝까지 모으기",
        cues=["공이 보이면 바로 두 손 포개기",
              "받을 때까지 손 떼지 않기",
              "엄지 두 개를 나란히"],
        why="두 손이 벌어지면 공이 한쪽 팔에만 맞아 옆으로 튑니다.",
        drill=_drill("손 모으기 반응 연습",
                     ["팔을 편하게 내리고 선다",
                      "동료가 공을 던지는 순간 두 손을 빠르게 포갠다",
                      "포갠 채로 받아 동료에게 돌려보낸다"],
                     "3세트 × 15회", "배구 리시브 손 모양 잡는 법"),
        strength_title="손 모으기",
        praise=["공이 한 면에 고르게 맞습니다."],
    ),
    "receive_height": Advice(
        title="허리 높이 몸 앞에서 받기",
        cues=["공이 허리 높이에 올 때 받기",
              "몸 앞에서, 몸 옆으로 받지 않기",
              "공이 높으면 한 걸음 물러나기"],
        why="공을 너무 높거나 낮은 곳에서 받으면 팔 각도를 맞추기 어려워 공이 엉뚱한 곳으로 갑니다.",
        drill=_drill("거리 맞추기 패스",
                     ["동료가 짧게·길게 번갈아 공을 던져 준다",
                      "발을 움직여 공이 허리 높이 몸 앞에 오도록 자리를 잡는다",
                      "자리를 잡은 뒤에만 팔을 모아 받는다"],
                     "3세트 × 12회", "배구 리시브 풋워크 공 밑으로 들어가기"),
        strength_title="좋은 받는 위치",
        praise=["발로 공을 따라가는 움직임이 좋습니다."],
    ),
    "receive_swing": Advice(
        title="팔은 휘두르지 말고 다리로 보내기",
        cues=["팔은 각도만, 힘은 다리로",
              "받은 뒤 손은 어깨 아래에서 멈추기",
              "무릎을 펴며 밀어 주기"],
        why="팔을 휘두르면 공의 세기와 높이를 조절할 수 없어 공이 너무 멀리 가거나 높이 솟습니다.",
        drill=_drill("무릎으로 보내는 패스",
                     ["동료와 3m 떨어져 선다",
                      "팔은 플랫폼 각도로 고정하고, 무릎을 펴는 힘만으로 공을 보낸다",
                      "손이 어깨 위로 올라가면 다시 한다"],
                     "3세트 × 15회", "배구 리시브 팔 스윙 하지 않기"),
        strength_title="다리로 보내는 패스",
        praise=["세터가 받기 좋은 부드러운 공이 나옵니다."],
    ),
    "receive_lean": Advice(
        title="상체를 앞으로, 체중을 공 쪽으로",
        cues=["어깨가 무릎보다 앞에",
              "공 쪽으로 기대듯이",
              "뒤로 젖히지 말고 앞으로 받아 내기"],
        why="상체가 서 있거나 뒤로 젖혀지면 공이 뒤로 튀거나 위로 솟고, 너무 숙이면 공이 바닥으로 떨어집니다.",
        drill=_drill("무릎 꿇고 패스",
                     ["한쪽 무릎을 꿇고 상체를 앞으로 숙인다",
                      "동료가 가볍게 던진 공을 플랫폼으로 받아 돌려보낸다",
                      "어깨가 무릎보다 앞에 있는 느낌을 익힌 뒤 서서 같은 자세로 받는다"],
                     "2세트 × 15회", "배구 리시브 상체 자세 체중 이동"),
        strength_title="체중을 실은 상체 자세",
        praise=["공을 앞으로 안정적으로 보낼 수 있는 자세입니다."],
    ),
})

# ---------- 블로킹 ----------
LIBRARY.update({
    "block_ready_hands": Advice(
        title="손을 들고 기다리는 준비 자세",
        cues=["손은 어깨~얼굴 높이, 손바닥은 네트 쪽",
              "팔꿈치는 몸 앞에, 손은 미리 위로",
              "공격수를 보면서 손은 내리지 않기"],
        why="손을 내리고 있으면 뛰면서 팔을 끌어올리느라 블로킹이 늦고, 손이 네트에 닿기도 쉽습니다.",
        drill=_drill("네트 앞 손 들고 스텝",
                     ["네트 앞 30cm에 서서 손을 얼굴 높이로 든다",
                      "옆으로 두 스텝 이동하는 동안 손 높이를 유지한다",
                      "멈춰서 바로 수직으로 뛰어 손을 네트 위로 뻗는다"],
                     "3세트 × 8회", "배구 블로킹 준비 자세 스텝"),
        strength_title="블로킹 준비 자세",
        praise=["빠른 블로킹의 출발점입니다."],
    ),
    "block_knee": Advice(
        title="반만 앉았다가 빠르게 뛰기",
        cues=["깊게 말고 반만 앉기",
              "앉자마자 바로 튀어 오르기",
              "공격수가 팔을 들 때 뛰기"],
        why="블로킹은 공격수와 타이밍을 맞추는 게 먼저입니다. 너무 깊게 앉으면 늦고, 안 앉으면 낮게 뜹니다.",
        drill=_drill("반 스쿼트 점프 블록",
                     ["네트 앞에 서서 무릎을 반쯤만 굽힌다",
                      "굽히자마자 바로 뛰어 두 팔을 네트 위로 뻗는다",
                      "착지하자마자 다시 반복한다"],
                     "3세트 × 8회", "배구 블로킹 점프 타이밍 연습"),
        strength_title="도약 준비",
        praise=["빠르게 뛰어오를 수 있는 좋은 반동입니다."],
    ),
    "block_jump": Advice(
        title="블로킹 점프 높이 키우기",
        cues=["팔은 몸 앞에서 바로 위로 밀기",
              "무릎과 발목 반동으로 수직으로",
              "어깨를 귀까지 으쓱"],
        why="블로킹 높이가 낮으면 공격수가 손 위로 쉽게 넘겨 칩니다.",
        drill=_drill("연속 블록 점프",
                     ["네트 앞에서 제자리 블록 점프를 연속으로 한다",
                      "매번 손이 네트 위로 넘어가는지 확인한다",
                      "착지하자마자 바로 다시 뛴다"],
                     "3세트 × 6회", "배구 블로킹 점프력 운동"),
        strength_title="블로킹 높이",
        praise=["높은 블로킹은 공격수에게 큰 압박이 됩니다."],
    ),
    "block_arms": Advice(
        title="두 팔을 끝까지 펴서 높은 벽",
        cues=["팔꿈치 쭉, 어깨는 귀에",
              "두 손은 공 하나 들어가지 않게 붙이기",
              "손가락 힘 있게 펴기"],
        why="팔이 굽으면 블로킹이 낮아지고, 강한 공에 손이 밀려 뒤로 넘어갑니다.",
        drill=_drill("벽 앞 팔 뻗기",
                     ["벽 앞에서 블록 점프를 한다",
                      "최고점에서 두 팔을 끝까지 펴 벽의 높은 곳을 두 손으로 짚는다",
                      "짚은 높이를 테이프로 표시하고 매번 그 위를 노린다"],
                     "3세트 × 8회", "배구 블로킹 팔 뻗는 법"),
        strength_title="곧게 뻗은 팔",
        praise=["단단한 벽처럼 공을 막을 수 있습니다."],
    ),
    "block_reach": Advice(
        title="손을 네트 너머로 넣기",
        cues=["손을 상대 코트 쪽으로 덮듯이",
              "손목을 살짝 아래로 꺾기",
              "팔이 뒤로 넘어가지 않게"],
        why="손이 수직이거나 뒤로 넘어가면 공이 손에 맞고 우리 코트로 떨어지거나 밖으로 튀어 나갑니다.",
        drill=_drill("네트 너머 공 누르기",
                     ["동료가 네트 위 상대 쪽에 공을 들고 있는다",
                      "블록 점프를 해서 두 손으로 그 공을 상대 코트 쪽 아래로 누른다",
                      "손이 네트를 넘어가는 느낌을 익힌다"],
                     "3세트 × 8회", "배구 블로킹 손 넘기기 연습"),
        strength_title="네트 너머로 뻗기",
        praise=["공을 상대 코트로 떨어뜨리는 공격적인 블로킹입니다."],
    ),
    "block_drift": Advice(
        title="먼저 이동하고 제자리에서 뛰기",
        cues=["스텝으로 먼저 가서 멈추고 뛰기",
              "뛴 자리에 내려오기",
              "몸이 네트 쪽으로 흐르지 않게"],
        why="이동하면서 뛰면 몸이 공중에서 흘러 네트 터치 반칙이 나거나 옆 선수와 부딪힙니다.",
        drill=_drill("스텝-멈춤-점프",
                     ["사이드 스텝 2번으로 옆으로 이동한다",
                      "두 발로 확실히 멈춘다",
                      "제자리에서 수직으로 뛰어 블록하고 같은 자리에 착지한다"],
                     "3세트 × 8회(좌우)", "배구 블로킹 사이드 스텝 이동"),
        strength_title="수직 점프",
        praise=["네트 터치 걱정 없는 깔끔한 블로킹입니다."],
    ),
    "block_landing": Advice(
        title="블로킹 뒤 안전한 착지",
        cues=["두 발로, 무릎 굽혀 사뿐히",
              "발 앞쪽부터 닿기",
              "착지 후 바로 뒤돌아 공 찾기"],
        why="블로킹 뒤 착지는 상대 발이나 공을 밟기 쉬워 발목 부상이 가장 많이 나는 순간입니다.",
        drill=_drill("조용한 착지 연습",
                     ["낮은 상자 위에서 두 발로 내려온다",
                      "발 앞쪽부터 닿으며 무릎을 굽혀 2초 멈춘다",
                      "익숙해지면 블록 점프 후 같은 착지를 한다"],
                     "2세트 × 10회", "배구 점프 착지 부상 예방 연습"),
        strength_title="안전한 착지",
        praise=["오래 운동하려면 가장 중요한 습관입니다."],
    ),
})

# ---------- 토스 ----------
LIBRARY.update({
    "set_hand_height": Advice(
        title="이마 위에서 받기",
        cues=["공 밑으로 먼저, 이마 위 창문으로 보기",
              "두 손으로 이마 위 삼각형",
              "공이 이마에 떨어지는 자리로 이동"],
        why="공을 낮은 곳에서 받으면 공을 잘 볼 수 없고 밀어 낼 거리가 짧아 정확도가 떨어집니다.",
        drill=_drill("이마 위 잡기",
                     ["동료가 공을 높이 던져 준다",
                      "공 밑으로 이동해 토스 손 모양으로 이마 위에서 공을 잡는다",
                      "잡은 자리가 이마 위 주먹 하나 높이인지 확인한 뒤 보낸다"],
                     "3세트 × 10회", "배구 오버핸드 패스 손 모양 이마 위"),
        strength_title="좋은 받는 위치",
        praise=["공 밑으로 빨리 들어가고 있다는 뜻입니다."],
    ),
    "set_elbow": Advice(
        title="팔꿈치를 굽혀 공 감싸 받기",
        cues=["팔꿈치는 어깨 너비로 벌려 굽히기",
              "공이 닿으면 살짝 받아 주고 밀기",
              "손가락으로 공을 감싸기"],
        why="팔을 편 채 받으면 공이 손에서 튕겨 나가 방향이 흔들리고 핸들링 반칙이 나기 쉽습니다.",
        drill=_drill("벽 토스",
                     ["벽에서 1m 떨어져 선다",
                      "팔꿈치를 굽힌 토스 자세로 벽에 공을 계속 보낸다",
                      "공이 손에 닿을 때 팔꿈치가 살짝 접혔다 펴지는 느낌을 익힌다"],
                     "3세트 × 30회", "배구 오버핸드 토스 벽 연습"),
        strength_title="부드러운 받기",
        praise=["손에 공이 오래 머물지 않는 깔끔한 토스입니다."],
    ),
    "set_extension": Advice(
        title="팔을 끝까지 뻗어 보내기",
        cues=["손끝이 목표를 가리킬 때까지",
              "공을 끝까지 따라가며 밀기",
              "손목만 튕기지 않기"],
        why="팔을 끝까지 뻗어야 토스의 거리와 높이가 매번 같아집니다.",
        drill=_drill("목표 맞히기 토스",
                     ["3~4m 앞에 동료가 머리 위로 손을 든다",
                      "토스한 뒤 팔을 뻗은 채 손끝이 동료 손을 가리키는지 멈춰서 확인한다",
                      "공이 동료 손에 떨어지면 1점"],
                     "3세트 × 10회", "배구 토스 정확도 연습"),
        strength_title="끝까지 뻗는 팔",
        praise=["일정한 토스를 만드는 좋은 마무리입니다."],
    ),
    "set_legs": Advice(
        title="다리 힘을 함께 쓰기",
        cues=["받을 때 무릎 살짝, 보낼 때 무릎 쭉",
              "팔과 다리를 한 번에 펴기",
              "온몸으로 밀어 올리기"],
        why="팔로만 토스하면 먼 곳으로 보낼 때 힘이 모자라고, 힘을 주다 보면 정확도가 떨어집니다.",
        drill=_drill("앉았다 일어나며 토스",
                     ["무릎을 굽혀 낮게 선다",
                      "혼자 공을 머리 위로 띄우고, 일어나는 힘으로 토스한다",
                      "점점 먼 거리로 보내 본다"],
                     "3세트 × 15회", "배구 토스 다리 사용"),
        strength_title="다리를 쓰는 토스",
        praise=["먼 곳까지 힘들이지 않고 보낼 수 있습니다."],
    ),
    "set_posture": Advice(
        title="공 밑에 먼저 가서 곧게 서기",
        cues=["공이 떨어질 곳에 먼저 가서 멈추기",
              "상체는 곧게, 공은 이마 위로",
              "몸을 숙여 손만 내밀지 않기"],
        why="공 밑에 늦게 들어가면 몸이 숙여지거나 젖혀져 토스 방향이 흔들립니다.",
        drill=_drill("공 밑 이동 토스",
                     ["동료가 앞·뒤·옆으로 공을 던져 준다",
                      "공이 떨어질 곳에 먼저 가서 멈추고 곧게 선다",
                      "이마 위에서 받아 동료에게 다시 토스한다"],
                     "3세트 × 10회", "배구 세터 풋워크 공 밑으로"),
        strength_title="곧은 자세",
        praise=["공 밑으로 빨리 이동하고 있습니다."],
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
    ("receive_height", "high"): ["공이 높으면 한 걸음 물러나 허리 높이에서"],
    ("receive_height", "low"): ["공이 떨어지기 전에 더 빨리 들어가기"],
    ("receive_lean", "back"): ["어깨가 무릎보다 앞에, 공 쪽으로 기대듯이"],
    ("receive_lean", "forward"): ["너무 숙이지 말고 등을 펴고 무릎으로 낮추기"],
    ("receive_ready_knee", "deep"): ["너무 깊게 앉지 말고 무릎은 가볍게"],
    ("block_reach", "flat"): ["너무 눕히지 말고 높이 위로 뻗은 뒤 손목만 덮기"],
    ("block_knee", "deep"): ["깊게 앉지 말고 반만 굽혔다 바로 뛰기"],
    ("set_elbow", "bent"): ["공이 얼굴까지 내려오기 전에, 이마 위에서 받기"],
    ("set_posture", "back"): ["공이 머리 뒤로 넘어가기 전에 한 걸음 뒤로"],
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
    if m["key"] == "receive_height" and m["value"] is not None:
        return "high" if m["value"] < 0 else "low"
    if m["key"] == "receive_lean" and m["value"] is not None:
        return "back" if m["value"] < 15 else "forward"
    if m["key"] == "receive_ready_knee" and m["value"] is not None and m["value"] < 100:
        return "deep"
    if m["key"] == "block_reach" and m["value"] is not None:
        return "back" if m["value"] < 5 else "flat"
    if m["key"] == "block_knee" and m["value"] is not None and m["value"] < 100:
        return "deep"
    if m["key"] == "set_elbow" and m["value"] is not None:
        return "straight" if m["value"] > 125 else "bent"
    if m["key"] == "set_posture" and m["value"] is not None:
        return "forward" if m["value"] > 20 else "back"
    return None


def _order(m: dict) -> tuple:
    injury_first = 0 if (m["key"] in ("landing_knee", "serve_landing_knee") and m["confidence"] == "high") else 1
    return (m["confidence"] == "low", m["status"] != "improve", injury_first, m.get("priority", 5))


def _reps_sentence(reps: dict | None) -> str:
    """여러 번 한 동작: 가장 좋았던·아쉬웠던 동작과, 매번 가장 들쭉날쭉한 항목."""
    if not reps or reps.get("count", 0) < 2:
        return ""
    times = {it["index"]: it["time_sec"] for it in reps.get("items", [])}
    out = f"이 영상에서 같은 동작을 {reps['count']}번 찾아 비교했어요."
    if reps.get("worst"):
        out += (f" {times.get(reps['best'])}초 동작이 가장 좋았고 {times.get(reps['worst'])}초 동작이 가장 아쉬웠어요.")
    spread = []
    for m in reps.get("metrics", []):
        rng = m["max"] - m["min"]
        unit = m.get("unit", "")
        big = (unit.startswith("°") and rng >= 20) or (unit[:1] in ("%", "c") and rng >= 10) \
            or (unit.startswith("초") and rng >= 0.15)
        if big:
            spread.append((rng / max(abs(m["avg"]), 1e-6), m))
    if spread:
        m = max(spread, key=lambda x: x[0])[1]
        u = {"°": "°", "%": "%", "c": "cm"}.get(m["unit"][:1], "초")
        lo, hi = (f"{m['min']:.0f}", f"{m['max']:.0f}") if u != "초" else (f"{m['min']:.2f}", f"{m['max']:.2f}")
        last = m["name"][-1]
        topic = "은" if "가" <= last <= "힣" and (ord(last) - 0xAC00) % 28 else "는"
        out += f" {m['name']}{topic} 매번 {lo}에서 {hi}{u}까지 달라져서, 같은 자세를 반복하는 연습이 필요해요."
    return out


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
    # 1) 원인 진단: 함께 나타난 증상들을 하나의 원인으로 묶어 설명한다
    diag = []
    for rule, ms in diagnose(report, _direction):
        if not all(m["key"] in LIBRARY for m in ms):
            continue
        low = all(m["confidence"] == "low" for m in ms)
        symptoms = ", ".join(f"'{m['name']}'" for m in ms)
        problem = " ".join(m["feedback"] for m in ms)
        if low:
            problem += " (촬영 각도 때문에 참고용)"
        main = LIBRARY[ms[0]["key"]]
        diag.append((low, Improvement(
            title=rule.title, problem=problem, why_it_matters=rule.why, how_to_fix=rule.cue,
            drill=main.drill, related_metric=ms[0]["key"], confidence="low" if low else "high",
            cause=rule.cause.format(symptoms=symptoms), plan=list(rule.plan), videos=video_links(rule.search),
            key=rule.key, covers=[m["key"] for m in ms], check=rule.check, myth=rule.myth,
        )))
    covered = {k for _, imp in diag for k in imp.covers}
    # 2) 진단에 묶이지 않은 개별 항목
    single = []
    for m in sorted((m for m in metrics if m["status"] in ("improve", "ok") and m["key"] not in covered), key=_order):
        adv = LIBRARY[m["key"]]
        cues = DIRECTIONAL_CUES.get((m["key"], _direction(m))) or adv.cues
        problem = m["feedback"]
        if m["confidence"] == "low":
            problem = problem + " (촬영 각도 때문에 참고용)"
        cause = cause_for(m, _direction)
        single.append((m, Improvement(
            title=adv.title, problem=problem, why_it_matters=adv.why, how_to_fix=rng.choice(cues),
            drill=adv.drill, related_metric=m["key"], confidence=m["confidence"],
            cause=cause,
            plan=[f"{i}단계: {step}" for i, step in enumerate(adv.drill.steps, 1)] + [f"분량: {adv.drill.dose}"],
            videos=video_links(adv.drill.youtube_search), key=m["key"], covers=[m["key"]],
        )))
    # 부상 위험(착지)이 확실하면 가장 먼저, 그다음 원인 진단, 그다음 개별 항목. 참고용은 뒤로.
    urgent = [imp for m, imp in single if _order(m)[:3] == (False, False, 0)]
    rest = [imp for m, imp in single if imp not in urgent]
    ranked = urgent + [imp for low, imp in diag if not low] + \
        [imp for imp in rest if imp.confidence != "low"] + [imp for low, imp in diag if low] + \
        [imp for imp in rest if imp.confidence == "low"]
    improvements = ranked[:max_improvements]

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
        if improvements[0].cause:
            summary += " " + improvements[0].cause
        focus = rng.choice(FOCUS).format(cue=improvements[0].how_to_fix)
    else:
        summary = rng.choice(SUMMARY_ALL_GOOD).format(skill=skill)
        focus = {
            "serve": "지금 동작을 유지하면서 코트의 여러 곳(왼쪽·가운데·오른쪽 뒤)을 노려 같은 자세가 나오는지 연습해 보세요.",
            "receive": "지금 자세를 유지하면서 빠른 서브·짧은 공·옆으로 오는 공에서도 같은 자세가 나오는지 연습해 보세요.",
            "block": "지금 자세를 유지하면서 좌우로 이동한 뒤에도 같은 높이·같은 팔 모양으로 뛰는지 연습해 보세요.",
            "toss": "지금 자세를 유지하면서 앞·뒤·옆에서 오는 공도 같은 위치(이마 위)에서 받는지 연습해 보세요.",
        }.get(report.get("skill"), "지금 동작을 유지하면서 다양한 토스 높이와 위치에서 같은 자세가 나오는지 연습해 보세요.")
    summary = (summary + " " + _reps_sentence(report.get("reps"))).strip()
    if report.get("view", "side") != "side" and "측면" not in summary:
        summary += " 이번 영상은 측면이 아닌 방향에서 찍혀 일부 판단은 참고용입니다."

    tips = []
    if report.get("view", "side") != "side":
        tips.append("선수 옆쪽(서브는 엔드라인과 나란히, 공격은 네트와 나란히, 리시브는 공이 오는 방향과 직각) "
                    "5~10m 떨어진 곳에서 찍으면 "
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
