import cv2
import numpy as np
import pytest

from volleycoach.jersey import _recognizer, box_from_pose, read_number, track_number

pytestmark = pytest.mark.skipif(_recognizer() is None, reason="글자 인식 모델(rapidocr-onnxruntime)이 없음")


def _player(num: str, size=(300, 160)):
    """검정 유니폼에 흰 등번호가 있는 사람 모양 그림. 사람 상자는 그림 전체."""
    h, w = size
    img = np.full((h, w, 3), 190, np.uint8)
    cv2.rectangle(img, (int(0.15 * w), int(0.12 * h)), (int(0.85 * w), int(0.55 * h)), (25, 25, 25), -1)   # 상의
    scale = 2.2 if len(num) == 1 else 1.8
    (tw, th), _ = cv2.getTextSize(num, cv2.FONT_HERSHEY_DUPLEX, scale, 5)
    cv2.putText(img, num, ((w - tw) // 2, int(0.2 * h) + th), cv2.FONT_HERSHEY_DUPLEX, scale, (245, 245, 245), 5)
    return img, [0, 0, w, h]


@pytest.mark.parametrize("num", ["7", "18", "25"])
def test_read_number(num):
    img, box = _player(num)
    got, conf = read_number(img, box)
    assert got == num and conf >= 0.8


def test_blank_shirt_has_no_number():
    img, box = _player("")
    assert read_number(img, box)[0] is None


def test_track_number_votes():
    img, box = _player("9")
    assert track_number(lambda f: img, {f: box for f in range(5)}) == "9"


def test_box_from_pose_adds_headroom():
    pts = np.array([[50.0, 40.0], [70.0, 200.0]])
    x, y, w, h = box_from_pose(pts, 640, 360)
    assert y < 40 and y + h == 200 and x < 50 and x + w > 70
