"""경기 영상 소리에서 우리 코트 주심의 호루라기 찾기.

주심 호루라기는 거의 한 가지 높은 음(보통 3~4.5kHz)이다. 두 가지로 분다.
- 서브 허락: 길게(약 1초) 한 번 → 몇 초 뒤 서브
- 랠리 끝: 짧게(한 번 또는 여러 번)

옆 코트 호루라기도 들릴 수 있어서, 길고 큰 '서브 호루라기'들로 우리 주심의 음 높이·크기를 먼저 익히고
그와 비슷한 소리만 남긴다. 서브 호루라기를 충분히 못 찾으면 소리는 쓰지 않는다(빈 목록).
"""

from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

SR = 16000
N, HOP = 1024, 256
BAND = (1800.0, 5500.0)
LONG = 0.6            # 이보다 길게 이어지면 서브 허락 호루라기
PITCH_TOL = 300.0     # 우리 주심 음 높이 ± (휘슬은 소리가 조금씩 떨린다)
LEVEL_TOL = 14.0      # 우리 주심 서브 호루라기보다 이만큼(dB) 넘게 작으면 옆 코트로 본다
PITCH_WIDE = 450.0    # 우리 주심 서브 호루라기만큼 크게 들리면 음이 이만큼 벗어나도 받는다(세게 불면 음이 올라간다)
LOUD_TOL = 4.0        # "만큼 크게" = 우리 주심 서브 호루라기보다 이만큼(dB) 안쪽


def read_audio(video_path: str | Path) -> np.ndarray | None:
    """영상의 소리(모노 16kHz). 소리가 없거나 ffmpeg가 없으면 None."""
    if not shutil.which("ffmpeg"):
        return None
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-i", str(video_path), "-vn", "-ac", "1", "-ar", str(SR),
           "-f", "s16le", "-"]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=1800)
    except (subprocess.SubprocessError, OSError):
        return None
    if r.returncode != 0 or len(r.stdout) < SR:
        return None
    return np.frombuffer(r.stdout, np.int16).astype(np.float32) / 32768.0


def _features(x: np.ndarray):
    """프레임마다 (가장 센 음 높이, 좁은 봉우리 비율, 전체 중 비율, 크기 dB). 긴 영상도 조금씩 나눠 계산."""
    f = np.fft.rfftfreq(N, 1 / SR)
    band = np.where((f > BAND[0]) & (f < BAND[1]))[0]
    above = f > 100
    win = np.hanning(N).astype(np.float32)
    out = []
    step = HOP * 4096                                  # 약 65초씩
    for s in range(0, max(1, len(x) - N), step):
        seg = x[s:s + step + N]
        if len(seg) < N:
            break
        fr = np.lib.stride_tricks.sliding_window_view(seg, N)[::HOP][:4096] * win
        S = np.abs(np.fft.rfft(fr, axis=1)).astype(np.float32) ** 2
        Sb = S[:, band]
        j = np.argmax(Sb, 1)
        cs = np.cumsum(np.pad(Sb, ((0, 0), (1, 0))), 1)
        lo, hi = np.clip(j - 3, 0, Sb.shape[1]), np.clip(j + 4, 0, Sb.shape[1])
        near = cs[np.arange(len(j)), hi] - cs[np.arange(len(j)), lo]
        out.append(np.stack([f[band][j], near / (Sb.sum(1) + 1e-12), near / (S[:, above].sum(1) + 1e-12),
                             10 * np.log10(near + 1e-12)], 1))
    return np.concatenate(out) if out else np.zeros((0, 4), np.float32)


def _segments(F: np.ndarray, min_dur: float = 0.08):
    """호루라기 같은(한 음이 뚜렷한) 소리가 이어진 구간들."""
    on_ = (F[:, 1] > 0.3) & (F[:, 2] > 0.12)
    dt = HOP / SR
    segs, start = [], None
    for i, v in enumerate(np.append(on_, False)):
        if v and start is None:
            start = i
        elif not v and start is not None:
            if (i - start) * dt >= min_dur:
                part = F[start:i]
                segs.append({"t": round(start * dt, 2), "dur": round((i - start) * dt, 2),
                             "f": float(np.median(part[:, 0])), "level": float(part[:, 3].max()),
                             "share": float(part[:, 2].mean())})
            start = None
    return segs


def long_cut(durs: list[float]) -> float:
    """서브 허락(길게)·랠리 끝(짧게) 호루라기를 가르는 길이. 보통 LONG(0.6초).

    랠리마다 서브 호루라기는 한 번, 끝 호루라기는 많아야 한 번이라 서브가 전체의 40%는 넘어야 한다.
    그보다 적으면 짧게 부는 주심이다(0.3~0.6초): 더 짧은 쪽에서 길이가 뚝 끊기는 곳(빈 구간)을 찾아 쓴다."""
    d = sorted(x for x in durs if x > 0)
    if len(d) < 12 or sum(x >= LONG for x in d) >= 0.4 * len(d):
        return LONG
    best, cut = 0.0, LONG
    for i in range(len(d) - 1):
        a, b = d[i], d[i + 1]
        if not (0.2 <= b <= LONG) or min(i + 1, len(d) - i - 1) < 0.25 * len(d):
            continue
        gap = np.log(b / a)
        if gap > best:
            best, cut = gap, (a * b) ** 0.5
    return round(cut, 3) if best >= np.log(1.15) else LONG


def find_whistles(x: np.ndarray | None) -> list[dict]:
    """우리 주심 호루라기: [{t(시작 초), dur, kind: "serve"|"end", f, level}]. 못 믿겠으면 []."""
    if x is None or len(x) < SR * 10:
        return []
    segs = _segments(_features(x))
    longs = [s for s in segs if s["dur"] >= LONG and s["share"] >= 0.3]
    if len(longs) < 3:                                 # 서브 호루라기를 충분히 못 찾음 → 소리는 쓰지 않는다
        return []
    pitch = float(np.median([s["f"] for s in longs]))
    level = float(np.median([s["level"] for s in longs]))
    ours = [s for s in segs
            if (abs(s["f"] - pitch) <= PITCH_TOL and s["level"] >= level - LEVEL_TOL)
            or (abs(s["f"] - pitch) <= PITCH_WIDE and s["level"] >= level - LOUD_TOL)]
    # 0.4초 안에 이어지는 조각은 한 번 분 것으로 묶는다(짧게 여러 번 부는 랠리 끝 호루라기)
    events: list[dict] = []
    for s in ours:
        if events and s["t"] - (events[-1]["t"] + events[-1]["dur"]) <= 0.4:
            e = events[-1]
            e["dur"] = round(s["t"] + s["dur"] - e["t"], 2)
            e["longest"] = max(e["longest"], s["dur"])
            e["level"] = max(e["level"], s["level"])
        else:
            events.append({"t": s["t"], "dur": s["dur"], "longest": s["dur"], "f": round(s["f"]), "level": s["level"]})
    cut = long_cut([e["longest"] for e in events])
    for e in events:
        e["kind"] = "serve" if e.pop("longest") >= cut else "end"
        e["level"] = round(e["level"], 1)
    log.info("whistles: pitch %.0f Hz, %d events, serve if >= %.2fs", pitch, len(events), cut)
    return events


def whistles_in(video_path: str | Path) -> list[dict]:
    try:
        return find_whistles(read_audio(video_path))
    except Exception:                                  # 소리 분석이 실패해도 경기 분석은 계속
        log.exception("whistle detection failed")
        return []


# ---------------------------------------------------------------- 두 영상 시간 맞추기
SYNC_HOP = 0.02          # 소리 세기 변화를 이 간격(초)으로 본다
SYNC_MAX_LAG = 3600.0    # 두 영상 시작 시각 차이는 이만큼까지


def _onsets(x: np.ndarray) -> np.ndarray:
    """소리가 갑자기 커지는 정도(20ms마다). 공 치는 소리·호루라기·함성은 두 폰에 다 같은 순간에 들어온다."""
    hop = int(SR * SYNC_HOP)
    n = len(x) // hop
    if n < 10:
        return np.zeros(0, np.float32)
    fr = x[:n * hop].reshape(n, hop)
    # 낮은 소리(웅웅거림·바람)는 폰마다 달라서 뺀다: 한 칸 앞과의 차이(고역 통과)로 세기를 잰다
    hi = np.diff(fr, axis=1)
    e = np.log10((hi.astype(np.float64) ** 2).mean(1) + 1e-10)
    d = np.maximum(0.0, np.diff(e, prepend=e[0]))
    d -= d.mean()
    return (d / (d.std() + 1e-9)).astype(np.float32)


def audio_offset(a: np.ndarray | None, b: np.ndarray | None) -> tuple[float, float] | None:
    """영상 a와 b의 시간 차이: b의 시각 = a의 시각 - lag. (lag 초, 확신 0~1). 맞출 수 없으면 None.

    두 영상 소리의 '갑자기 커지는 순간'들을 통째로 겹쳐 보며 가장 잘 겹치는 어긋남을 찾는다."""
    if a is None or b is None:
        return None
    oa, ob = _onsets(a), _onsets(b)
    if len(oa) < 500 or len(ob) < 500:          # 10초도 안 되는 소리
        return None
    n = 1 << int(np.ceil(np.log2(len(oa) + len(ob))))
    c = np.fft.irfft(np.fft.rfft(oa, n) * np.conj(np.fft.rfft(ob, n)), n)
    lags = np.concatenate([np.arange(0, len(oa)), np.arange(-len(ob) + 1, 0)])   # a의 k칸 = b의 k - lag 칸
    val = np.concatenate([c[:len(oa)], c[n - len(ob) + 1:]])
    over = np.minimum(len(oa), len(ob) + lags) - np.maximum(0, lags)            # 겹치는 길이
    ok = (over >= min(len(oa), len(ob)) * 0.3) & (np.abs(lags) * SYNC_HOP <= SYNC_MAX_LAG)
    if not ok.any():
        return None
    score = np.where(ok, val / np.maximum(over, 1), -np.inf)
    k = int(np.argmax(score))
    best = score[k]
    far = np.abs(lags - lags[k]) * SYNC_HOP > 1.0                               # 1초 넘게 떨어진 곳 중 두 번째
    second = float(np.max(np.where(ok & far, score, -np.inf)))
    conf = float(np.clip((best - second) / max(best, 1e-9) * 2, 0, 1)) if np.isfinite(second) else 1.0
    return round(float(lags[k]) * SYNC_HOP, 3), round(conf, 3)
