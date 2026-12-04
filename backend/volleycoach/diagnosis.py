"""원인 진단: 측정 항목 여러 개를 함께 보고 '무엇이 부족해서 이런 모습이 나오는지'와 훈련 순서를 정한다.

측정 항목 하나만 보고 "팔을 펴세요"라고 하는 대신, 함께 나타난 증상들의 공통 원인을 찾아
원인 → 보이는 모습 → 훈련(1단계·2단계…) 순서로 설명한다. 규칙은 위에서부터 먼저 맞는 것을 쓴다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import quote_plus

from .feedback import VideoLink


def video_links(query: str) -> list[VideoLink]:
    """유튜브 영상 검색과 쇼츠 검색 링크. 누르면 유튜브(앱)로 바로 열린다."""
    return [
        VideoLink(title=f"유튜브 영상: {query}", url=f"https://www.youtube.com/results?search_query={quote_plus(query)}",
                  kind="search"),
        VideoLink(title=f"쇼츠로 짧게: {query}",
                  url=f"https://www.youtube.com/results?search_query={quote_plus(query + ' #shorts')}", kind="shorts"),
    ]


# ---------- 항목별 원인 설명: 이 수치가 나오는 흔한 원인 ----------
# (항목 key, 방향) → 원인. 방향이 없으면 (key, None).
CAUSES: dict[tuple[str, str | None], str] = {
    # 스파이크
    ("knee_load", None): "마지막 두 스텝에서 체중을 낮게 싣지 못해, 다리가 용수철처럼 눌렸다가 튕길 준비가 덜 된 것으로 보입니다.",
    ("knee_load", "deep"): "마지막 스텝이 느리거나 보폭이 짧아 멈춰 서듯 깊게 앉게 되는 것으로 보입니다.",
    ("arm_backswing", None): "도움닫기 내내 팔을 앞에 둔 채 달려, 마지막 스텝에서 팔을 뒤로 보낼 시간이 없는 것으로 보입니다.",
    ("jump_height", None): "도약 직전 무릎 굽힘과 팔 반동이 한 박자로 합쳐지지 않아 힘이 위로 다 전달되지 않는 것으로 보입니다.",
    ("elbow_cocking", None): "공중에서 팔을 들어 올리는 동작이 늦거나 생략되어, 활 당기기 없이 바로 휘두르는 것으로 보입니다.",
    ("elbow_contact", None): "공이 머리 위 앞이 아니라 머리 가까이나 뒤에 와서, 팔을 다 펴지 못한 채 맞히는 것으로 보입니다.",
    ("arm_reach", None): "도움닫기 위치나 타이밍이 토스와 맞지 않아 공이 몸 옆·뒤에 놓이는 것으로 보입니다.",
    ("contact_timing", "early"): "도움닫기를 너무 일찍 출발해 아직 올라가는 중에 공을 만나는 것으로 보입니다.",
    ("contact_timing", "late"): "도움닫기 출발이 늦어 최고점을 지나 내려오면서 공을 만나는 것으로 보입니다.",
    ("landing_knee", None): "공중에서 균형을 잃었거나 착지를 준비하지 않고 내려와, 다리를 편 채 바닥에 닿는 것으로 보입니다.",
    # 서브
    ("serve_toss_arm", None): "손목·팔꿈치로 공을 던지듯 올려 토스 높이와 위치가 매번 달라지는 것으로 보입니다.",
    ("serve_elbow_cocking", None): "토스에 신경 쓰느라 때리는 팔을 늦게 들어, 팔꿈치가 처진 채 스윙이 시작되는 것으로 보입니다.",
    ("serve_elbow_contact", None): "공을 기다리다 공이 떨어진 뒤에 맞히거나 토스가 낮아, 팔을 펼 공간이 없는 것으로 보입니다.",
    ("serve_arm_reach", None): "토스가 때리는 어깨 앞 위로 가지 않고 옆이나 뒤로 가서 몸이 끌려가는 것으로 보입니다.",
    ("serve_body_lean", "back"): "토스가 머리 뒤로 가서 몸이 뒤로 젖혀진 채 공을 퍼 올리는 것으로 보입니다.",
    ("serve_body_lean", "forward"): "토스가 너무 앞으로 가서 몸을 숙여 따라가며 맞히는 것으로 보입니다.",
    ("serve_weight_shift", None): "발을 내딛지 않고 선 자리에서 팔 힘만으로 보내는 것으로 보입니다.",
    ("serve_float_stop", None): "강하게 치려고 팔을 끝까지 휘둘러 공에 회전이 걸리는 것으로 보입니다.",
    ("serve_jump_height", None): "토스가 낮거나 가까워서 도움닫기를 충분히 하지 못하는 것으로 보입니다.",
    ("serve_contact_timing", "early"): "토스가 낮아 다 올라가기 전에 공이 내려오는 것으로 보입니다.",
    ("serve_contact_timing", "late"): "토스가 높거나 출발이 빨라 최고점에서 공을 기다리다 내려오는 것으로 보입니다.",
    ("serve_landing_knee", None): "스윙에 집중하느라 착지 준비 없이 다리를 편 채 내려오는 것으로 보입니다.",
    # 리시브
    ("receive_ready_knee", None): "공이 오기 전 긴장을 풀고 서 있어, 몸을 낮추는 데 시간이 걸리는 것으로 보입니다.",
    ("receive_ready_knee", "deep"): "너무 낮게 앉아 있어 오히려 발을 떼기 어려운 자세로 보입니다.",
    ("receive_contact_knee", None): "발이 공 밑으로 늦게 들어가 몸은 높고 팔만 내밀어 받는 것으로 보입니다.",
    ("receive_platform", None): "손을 늦게 모으거나 팔에 힘이 빠져 팔꿈치가 굽은 채 공을 맞는 것으로 보입니다.",
    ("receive_hands", None): "공이 온 뒤에야 손을 모으기 시작해, 맞는 순간까지 손이 다 모이지 않은 것으로 보입니다.",
    ("receive_height", "high"): "공 밑으로 충분히 물러나거나 낮추지 못해 공을 가슴 높이에서 받는 것으로 보입니다.",
    ("receive_height", "low"): "공 쪽으로 늦게 움직여 공이 떨어질 때까지 따라가 받는 것으로 보입니다.",
    ("receive_swing", None): "공을 멀리 보내려고 다리 대신 팔을 휘둘러 힘을 내는 것으로 보입니다.",
    ("receive_lean", "back"): "공을 무서워하거나 피하려고 상체가 서거나 뒤로 빠지는 것으로 보입니다.",
    ("receive_lean", "forward"): "무릎 대신 허리를 숙여 몸을 낮추는 것으로 보입니다.",
    # 블로킹
    ("block_ready_hands", None): "공격수를 보며 기다리는 동안 손을 내려 두어, 뛰면서 손을 끌어올리느라 늦는 것으로 보입니다.",
    ("block_knee", None): "무릎을 거의 굽히지 않고 뛰어 점프 힘이 부족한 것으로 보입니다.",
    ("block_knee", "deep"): "너무 깊게 앉았다가 뛰어 공격수보다 늦게 올라가는 것으로 보입니다.",
    ("block_jump", None): "팔 반동 없이 다리 힘만으로 뛰거나, 이동이 덜 끝난 상태에서 뛰는 것으로 보입니다.",
    ("block_arms", None): "손을 늦게 올려 공중에서 팔을 다 펴기 전에 공이 오는 것으로 보입니다.",
    ("block_reach", "back"): "네트에 닿을까 봐 손을 몸 위나 뒤쪽으로 올리는 것으로 보입니다.",
    ("block_reach", "flat"): "공을 잡으러 몸이 앞으로 쏠리며 팔이 눕는 것으로 보입니다.",
    ("block_drift", None): "이동이 끝나기 전에 뛰어 공중에서 몸이 계속 흘러가는 것으로 보입니다.",
    ("block_landing", None): "공중에서 몸이 흘러 균형을 잃은 채 다리를 편 상태로 내려오는 것으로 보입니다.",
    # 토스
    ("set_hand_height", None): "공 밑으로 늦게 들어가 공이 얼굴·가슴 앞까지 내려온 뒤에 받는 것으로 보입니다.",
    ("set_elbow", "straight"): "손을 미리 높이 뻗고 기다려, 공을 받아 줄 여유 없이 손끝으로 튕기는 것으로 보입니다.",
    ("set_elbow", "bent"): "공이 너무 내려온 뒤에 받아 팔꿈치가 많이 접히는 것으로 보입니다.",
    ("set_extension", None): "손목 힘으로만 튕겨 보내 팔을 끝까지 뻗지 않는 것으로 보입니다.",
    ("set_legs", None): "다리는 멈춘 채 팔로만 보내, 먼 곳으로 보낼 때 힘이 모자라는 것으로 보입니다.",
    ("set_posture", "forward"): "공 밑에 늦게 도착해 몸을 숙여 손을 내미는 것으로 보입니다.",
    ("set_posture", "back"): "공이 머리 위를 지나간 뒤에 받아 몸이 뒤로 젖혀지는 것으로 보입니다.",
}


@dataclass
class Rule:
    key: str
    skill: str
    title: str
    needs: list[str]                    # 이 항목들이 모두 '개선 필요/보통'이어야 함 (key 또는 key:방향)
    any_of: list[str] = field(default_factory=list)   # 이 중 하나 이상도 '개선 필요/보통'
    cause: str = ""                     # 원인 → 모습 설명 ({symptoms}에 보이는 모습 목록이 들어감)
    why: str = ""
    cue: str = ""
    plan: list[str] = field(default_factory=list)
    search: str = ""


RULES: list[Rule] = [
    # ---------- 스파이크 ----------
    Rule("spike_approach_timing", "spike", "도움닫기 출발 타이밍과 위치 맞추기",
         ["contact_timing"], ["elbow_contact", "arm_reach"],
         "도움닫기를 시작하는 순간이 토스와 맞지 않아 공이 머리 위 앞에 오지 않습니다. 그래서 {symptoms} 모습이 함께 나타나는 것으로 보입니다.",
         "타점 문제처럼 보여도 원인은 팔이 아니라 발(출발 타이밍·위치)인 경우가 많습니다. 발을 먼저 맞춰야 팔이 저절로 펴집니다.",
         "토스가 꼭대기에 닿는 순간 출발",
         ["1단계: 셀프 토스 후 꼭대기에서 출발해 최고점에서 두 손으로 공 잡기 (3세트 × 8회)",
          "2단계: 동료 토스에 맞춰 도움닫기만 하고, 공이 때리는 어깨 앞 위에 오는지 확인 (2세트 × 10회)",
          "3단계: 같은 타이밍으로 실제 스파이크, 팔을 끝까지 펴서 치기 (3세트 × 8회)"],
         "배구 스파이크 도움닫기 타이밍 연습"),
    Rule("spike_power_chain", "spike", "다리와 팔 반동을 한 박자로 모으기",
         ["jump_height"], ["knee_load", "arm_backswing"],
         "마지막 스텝에서 무릎 굽힘과 팔 반동이 충분하지 않거나 따로 놀아, 다리 힘이 위로 다 전달되지 않습니다. 그래서 {symptoms} 모습이 나타나는 것으로 보입니다.",
         "점프 높이는 근력보다 '무릎 굽힘 + 팔 스윙 + 도약'을 한 박자로 합치는 기술에서 먼저 좋아집니다.",
         "마지막 두 스텝 '쿵-쿵'에 팔을 뒤로, 뛰면서 위로",
         ["1단계: 제자리에서 팔 없이 / 팔 써서 번갈아 점프해 반동 차이 느끼기 (3세트 × 10회)",
          "2단계: 마지막 두 스텝만 밟고 팔 백스윙과 함께 점프 (3세트 × 8회)",
          "3단계: 전체 도움닫기로 점프 후 높이 표시(벽 테이프) 확인 (3세트 × 6회)",
          "보강: 주 2~3회 박스 점프·스쿼트 점프로 하체 탄력 키우기"],
         "배구 스파이크 점프 높이 도움닫기 팔 스윙"),
    Rule("spike_arm_swing", "spike", "활 당기기부터 다시 만드는 팔 스윙",
         ["elbow_cocking"], ["elbow_contact", "arm_reach"],
         "공중에서 팔꿈치를 높이 끌어올리는 '활 당기기' 없이 바로 휘두르고 있습니다. 그래서 {symptoms} 모습이 함께 나타나는 것으로 보입니다.",
         "스윙의 높이와 힘은 팔꿈치를 먼저 높이 드는 준비 동작에서 나옵니다. 이 순서가 무너지면 어깨에도 부담이 갑니다.",
         "팔꿈치 먼저 귀 위로, 손은 그다음",
         ["1단계: 거울 앞에서 활 당기기 자세 3초 멈춤 → 천천히 스윙 (2세트 × 15회)",
          "2단계: 제자리 점프하며 활 당기기 → 벽 때리기 (3세트 × 10회)",
          "3단계: 도움닫기 스파이크에서 활 당기기 확인 (3세트 × 8회)"],
         "배구 스파이크 팔 스윙 활 당기기 자세"),
    # ---------- 서브 ----------
    Rule("serve_toss_root", "serve", "토스부터 일정하게 만들기",
         ["serve_toss_arm"], ["serve_arm_reach", "serve_elbow_contact", "serve_body_lean"],
         "토스를 팔을 편 채 들어 올리지 못해 공 위치가 매번 달라지고, 몸이 공을 따라가게 됩니다. 그래서 {symptoms} 모습이 함께 나타나는 것으로 보입니다.",
         "서브 문제의 대부분은 스윙이 아니라 토스에서 시작합니다. 토스가 일정해지면 타점과 자세가 함께 좋아집니다.",
         "토스는 던지지 말고 팔을 편 채 들어 올리기",
         ["1단계: 토스만 10번 — 앞발 앞 한 뼘에 떨어지는지 확인 (3세트)",
          "2단계: 같은 토스에서 때리지 않고 손바닥으로 공을 '찍어' 보기 (2세트 × 10회)",
          "3단계: 실제 서브, 10개 중 들어간 개수 기록 (3세트)"],
         "배구 서브 토스 연습 방법"),
    Rule("serve_body_drive", "serve", "몸으로 미는 서브 만들기(체중 이동)",
         ["serve_weight_shift"], ["serve_body_lean", "serve_float_stop", "serve_elbow_cocking"],
         "앞발로 체중을 옮기지 못하고 선 자리에서 팔로만 치고 있습니다. 그래서 {symptoms} 모습이 함께 나타나는 것으로 보입니다.",
         "팔로만 치면 힘을 내려고 팔을 크게 휘두르게 되고, 공이 뜨거나 회전이 걸립니다. 체중 이동이 힘을 대신해 줍니다.",
         "토스와 함께 앞발 한 걸음, 체중을 실으며 '탁'",
         ["1단계: 공 없이 '토스 동작 + 앞발 내딛기 + 스윙'을 리듬으로 익히기 (2세트 × 15회)",
          "2단계: 엔드라인 한 걸음 뒤에서 한 걸음 서브 (3세트 × 10회)",
          "3단계: 끊어 치기로 무회전 확인하며 서브 (3세트 × 10회)"],
         "배구 플로터 서브 체중 이동"),
    Rule("serve_jump_timing", "serve", "점프 서브 토스-출발 타이밍 맞추기",
         ["serve_contact_timing"], ["serve_jump_height", "serve_elbow_contact", "serve_arm_reach"],
         "토스 높이와 도움닫기 출발이 맞지 않아 최고점에서 공을 만나지 못합니다. 그래서 {symptoms} 모습이 함께 나타나는 것으로 보입니다.",
         "점프 서브는 토스가 일정해야 도움닫기가 일정해집니다. 출발 신호를 토스 꼭대기에 맞추세요.",
         "토스 높이는 매번 같게, 꼭대기에서 출발",
         ["1단계: 같은 높이·같은 위치로 토스만 10번 (3세트)",
          "2단계: 토스 후 도움닫기해 최고점에서 공 잡기 (3세트 × 8회)",
          "3단계: 실제 점프 서브 (3세트 × 6회)"],
         "배구 점프 서브 토스 타이밍"),
    # ---------- 리시브 ----------
    Rule("receive_late_feet", "receive", "발로 먼저 공 밑에 들어가기",
         ["receive_contact_knee"], ["receive_height", "receive_swing", "receive_lean:back", "receive_ready_knee"],
         "공이 올 때 발이 늦게 움직여 몸이 공 밑에 들어가지 못하고, 팔로 공을 맞추러 갑니다. 그래서 {symptoms} 모습이 함께 나타나는 것으로 보입니다.",
         "리시브는 팔이 아니라 발로 합니다. 공 밑에 먼저 도착하면 낮은 자세와 팔 각도가 저절로 따라옵니다.",
         "팔보다 발이 먼저, 공 밑에 도착해서 받기",
         ["1단계: 준비 자세에서 좌·우·앞 신호에 맞춰 두 스텝 이동 후 멈추기 (3세트 × 30초)",
          "2단계: 동료가 던진 공 밑으로 이동해 '잡기'만 하기 (3세트 × 10회)",
          "3단계: 같은 이동 후 플랫폼으로 받아 목표로 보내기 (3세트 × 12회)"],
         "배구 리시브 풋워크 공 밑으로 들어가기"),
    Rule("receive_platform_prep", "receive", "손 모양을 미리 준비하기",
         ["receive_platform"], ["receive_hands"],
         "공이 온 뒤에야 손을 모으기 시작해 플랫폼이 완성되기 전에 공을 맞습니다. 그래서 {symptoms} 모습이 함께 나타나는 것으로 보입니다.",
         "손 모양은 공을 보자마자 만들어 두어야 맞는 순간 평평한 면이 됩니다.",
         "공이 보이면 바로 두 손 포개고 팔 쭉",
         ["1단계: 신호에 맞춰 0.5초 안에 손 포개고 팔 펴기 (3세트 × 15회)",
          "2단계: 혼자 공 띄워 받기 — 팔꿈치가 굽으면 처음부터 (3세트 × 연속 20회)",
          "3단계: 동료 서브 리시브, 손 모양 유지 확인 (3세트 × 10회)"],
         "배구 언더핸드 패스 플랫폼 만들기"),
    # ---------- 블로킹 ----------
    Rule("block_move_then_jump", "block", "이동을 끝내고 제자리에서 뛰기",
         ["block_drift"], ["block_jump", "block_arms", "block_landing"],
         "이동이 끝나기 전에 뛰어 공중에서 몸이 흘러갑니다. 그래서 {symptoms} 모습이 함께 나타나는 것으로 보입니다.",
         "몸이 흐르면 점프 힘이 옆으로 새고 팔도 다 펴지지 않으며, 네트 터치와 착지 부상 위험도 커집니다.",
         "스텝으로 먼저 가서 '멈춤', 그다음 수직 점프",
         ["1단계: 사이드 스텝 2번 → 두 발로 확실히 멈추기 (3세트 × 8회, 좌우)",
          "2단계: 멈춘 뒤 수직 블록 점프, 같은 자리에 착지 (3세트 × 8회)",
          "3단계: 공격수 위치를 보고 이동-멈춤-점프 (3세트 × 6회)"],
         "배구 블로킹 사이드 스텝 이동"),
    Rule("block_hands_late", "block", "손을 들고 기다리는 블로킹",
         ["block_ready_hands"], ["block_arms", "block_reach"],
         "기다리는 동안 손이 내려가 있어, 뛰면서 팔을 끌어올리느라 공중에서 팔을 다 뻗지 못합니다. 그래서 {symptoms} 모습이 함께 나타나는 것으로 보입니다.",
         "블로킹은 손이 이미 올라가 있어야 빠르고 높게 네트 너머로 넣을 수 있습니다.",
         "손은 얼굴 높이에서 대기, 위로 밀어 올리기",
         ["1단계: 손을 얼굴 높이로 든 채 사이드 스텝 (3세트 × 30초)",
          "2단계: 제자리에서 손을 위로 밀어 올리며 블록 점프 (3세트 × 8회)",
          "3단계: 네트 너머 공 누르기 (3세트 × 8회)"],
         "배구 블로킹 준비 자세 손 위치"),
    # ---------- 토스 ----------
    Rule("set_late_under_ball", "toss", "공 밑에 먼저 도착하기",
         ["set_hand_height"], ["set_posture", "set_elbow"],
         "공 밑으로 늦게 들어가 공이 이마 위가 아닌 얼굴·가슴 앞까지 내려온 뒤에 받습니다. 그래서 {symptoms} 모습이 함께 나타나는 것으로 보입니다.",
         "토스의 정확도는 손보다 발에서 먼저 결정됩니다. 공 밑에 먼저 가서 멈추면 받는 위치와 자세가 함께 좋아집니다.",
         "공이 떨어질 곳에 먼저 가서 멈추기",
         ["1단계: 동료가 던진 공 밑으로 이동해 이마 위에서 잡기 (3세트 × 10회)",
          "2단계: 잡은 자리에서 바로 토스 (3세트 × 10회)",
          "3단계: 앞·뒤·옆에서 오는 공을 이동 후 토스 (3세트 × 10회)"],
         "배구 세터 풋워크 공 밑으로"),
    Rule("set_arms_only", "toss", "팔과 다리를 함께 펴는 토스",
         ["set_legs"], ["set_extension"],
         "다리는 멈춘 채 팔로만, 그것도 손목 위주로 공을 보내고 있습니다. 그래서 {symptoms} 모습이 함께 나타나는 것으로 보입니다.",
         "팔로만 보내면 먼 토스에서 힘이 모자라 손목을 더 쓰게 되고, 거리와 높이가 매번 달라집니다.",
         "무릎과 팔을 한 번에 쭉",
         ["1단계: 앉았다 일어나는 힘으로 혼자 토스 (3세트 × 15회)",
          "2단계: 3m → 5m로 거리를 늘리며 목표 맞히기 (3세트 × 10회)",
          "3단계: 토스 후 손끝이 목표를 가리키는지 멈춰 확인 (3세트 × 10회)"],
         "배구 토스 다리 사용 오버핸드 패스"),
]


def _bad(m: dict) -> bool:
    return m["status"] in ("improve", "ok") and m.get("confidence", "high") != "skip"


def _match(token: str, metrics: dict, direction) -> bool:
    key, _, want = token.partition(":")
    m = metrics.get(key)
    if not m or not _bad(m):
        return False
    return not want or direction(m) == want


def diagnose(report: dict, direction) -> list[tuple[Rule, list[dict]]]:
    """맞는 진단 규칙과 그 규칙이 설명하는 항목들. 한 항목은 한 진단에만 쓴다."""
    metrics = {m["key"]: m for m in report.get("metrics", [])}
    used: set[str] = set()
    found = []
    for r in RULES:
        if r.skill != report.get("skill", "spike"):
            continue
        if not all(_match(t, metrics, direction) for t in r.needs):
            continue
        extra = [t for t in r.any_of if _match(t, metrics, direction)]
        if r.any_of and not extra:
            continue
        keys = [t.partition(":")[0] for t in r.needs + extra]
        if used & set(keys):
            continue
        used |= set(keys)
        found.append((r, [metrics[k] for k in keys]))
    return found


def cause_for(m: dict, direction) -> str:
    return CAUSES.get((m["key"], direction(m))) or CAUSES.get((m["key"], None), "")
