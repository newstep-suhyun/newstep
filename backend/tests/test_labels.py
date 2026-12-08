"""정답 데이터(labels.py)와 샘플 점검 오차 요약(samples/run.py)."""
import importlib.util
from pathlib import Path

from volleycoach.labels import Labels, as_sample, errors


def test_errors_and_sample_from_corrections(tmp_path):
    lab = Labels(tmp_path)
    lab.save("a" * 32, {"skill": "spike", "fps": 30.0, "moments": {"contact": 4.9}, "auto": {"contact": 4.8},
                        "point": [120, 0.5, 0.4], "precise": True})
    lab.save("b" * 32, {"skill": "spike", "fps": 30.0, "moments": {"contact": 2.0, "landing": 2.5},
                        "auto": {"contact": 2.1, "landing": 2.5}, "pick": {"t": 2.0, "x": 0.3, "y": 0.5}})
    e = errors(lab.all())
    assert e["contact"]["n"] == 2 and abs(e["contact"]["mean"] - 0.1) < 1e-9 and e["contact"]["early"] == 0.5
    assert e["landing"] == {"n": 1, "mean": 0.0, "early": 0.0}
    assert as_sample(lab.get("a" * 32)) is None                     # 영상을 보관하지 않으면 샘플로 못 쓴다
    src = tmp_path / "in.mp4"
    src.write_bytes(b"video")
    assert lab.keep_video("a" * 32, src) == "a" * 32 + ".mp4"
    s = as_sample(lab.get("a" * 32))
    assert s["tap"] == {"t": 4.0, "x": 0.5, "y": 0.4} and s["precise"] and s["events"]["contact"] == [4.9, 0.1]
    assert s["checked_by"] == "user" and s["file"] == "a" * 32 + ".mp4"


def test_sample_runner_error_summary():
    spec = importlib.util.spec_from_file_location("sample_run", Path(__file__).parent.parent / "samples" / "run.py")
    run = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run)
    out = run.error_summary({"x": [{"name": "contact", "err": -0.2}, {"name": "분석"}],
                             "y": [{"name": "contact", "err": -0.1}, {"name": "landing", "err": 0.02}]})
    assert out[0].startswith("- contact: 2건 · 평균 오차 0.15초 · 평균 차이 -0.15초 (일찍 잡는 편)")
    assert out[1] == "- landing: 1건 · 평균 오차 0.02초 · 평균 차이 +0.02초"
