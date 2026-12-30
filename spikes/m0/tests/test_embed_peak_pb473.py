"""PB-473: the embedding server's memory in Full mode.

On the owner's Mac (M1 Max) the int8 CPU session rests at about 940 MB and ONNX Runtime keeps the largest model call's
buffers for the server's life: one request of 16 texts of 512 tokens lifted it to about 1.71 GB. A model call on the
CPU model now holds at most MAX_CALL_TOKENS padded tokens (texts x the longest of them, 8 x 512), which kept that peak
at about 1.32 GB with the same total time. Up to 8 texts (live lines, the index pass) stay one call as before, so
their vectors do not change. And the int8 session is really freed after the move to CoreML, and comes back when
CoreML fails.
"""
import gc
import threading
import weakref

import pytest

np = pytest.importorskip("numpy")
from livetips_m0 import embed_server as E  # noqa: E402


def _engine(cls=E.Engine):
    eng = cls.__new__(cls)
    eng.lock = threading.Lock()
    eng.calls = []
    eng.counted = []

    def run(texts):
        eng.calls.append(list(texts))
        return np.array([[float(len(t)), 1.0] for t in texts], dtype=np.float32)

    def counts(texts):                  # one token a character, cut at 512 as the real tokenizer does
        eng.counted.append(len(texts))
        return [min(len(t), 512) for t in texts]
    eng._run = run
    eng.token_counts = counts
    return eng


def test_long_texts_go_to_the_model_in_calls_of_at_most_4096_tokens():
    eng = _engine()
    texts = ["x" * (600 + k) for k in range(16)]          # 16 texts past 512 tokens: the 1.71 GB request
    out = E.Engine.embed(eng, texts)
    assert len(eng.calls) == 2 and [len(c) for c in eng.calls] == [8, 8]
    for c in eng.calls:
        assert len(c) * max(min(len(t), 512) for t in c) <= E.MAX_CALL_TOKENS == 4096
    assert out[:, 0].tolist() == [float(len(t)) for t in texts]            # answers stay in the request's order


def test_up_to_eight_texts_stay_one_call_without_a_tokenizer_pass():
    eng = _engine()
    E.Engine.embed(eng, ["x" * 600] * 8)                 # an index pass batch: the same call as before
    E.Engine.embed(eng, ["When is the release?"])        # a live line
    assert [len(c) for c in eng.calls] == [8, 1] and eng.counted == []


def test_short_texts_keep_calls_of_sixteen():
    eng = _engine()
    E.Engine.embed(eng, ["y" * 200] * 32)                # 16 x 200 tokens fit: two calls of BATCH as before
    assert [len(c) for c in eng.calls] == [16, 16]


def test_mixed_lengths_grow_the_call_until_the_budget():
    eng = _engine()
    texts = ["a" * 100] * 10 + ["b" * 500] * 6           # sorted short first: 10 short fit, the long ones split
    E.Engine.embed(eng, texts)
    sizes = [len(c) for c in eng.calls]
    assert sum(sizes) == 16 and all(n <= E.BATCH for n in sizes)
    for c in eng.calls:
        assert len(c) * max(len(t) for t in c) <= 4096 or len(c) == 1


def test_plan_calls():
    assert E.plan_calls([512] * 16, 16, 4096) == [list(range(8)), list(range(8, 16))]
    assert E.plan_calls([512] * 3, 16, 1000) == [[0], [1], [2]]           # one text always makes a call
    assert E.plan_calls([10] * 20, 16, 4096) == [list(range(16)), list(range(16, 20))]
    assert E.plan_calls([10] * 20, 16, None) == [list(range(16)), list(range(16, 20))]   # no budget: BATCH only
    assert E.plan_calls([], 16, 4096) == []


def test_coreml_keeps_its_calls_of_batch_texts():
    """CoreML runs fixed shapes and keeps no int8 buffers: its calls stay as they were (BATCH texts)."""
    eng = _engine(E.CoreMLEngine)
    E.Engine.embed(eng, ["x" * 600] * 16)
    assert [len(c) for c in eng.calls] == [16] and E.CoreMLEngine.max_call_tokens is None


class _Eng:
    def __init__(self):
        self.fail = False

    def token_counts(self, texts):
        return [8 if len(t) < 100 else (90 if len(t) < 500 else (190 if len(t) < 1000 else 400)) for t in texts]

    def embed(self, texts):
        if self.fail:
            raise RuntimeError("CoreML went away")
        return np.array([[1.0, float(len(t) % 7)] / np.linalg.norm([1.0, float(len(t) % 7)]) for t in texts],
                        dtype=np.float32)


def test_the_int8_session_is_released_after_the_move_and_comes_back_when_coreml_fails():
    made = []

    def make_cpu():
        e = _Eng()
        made.append(weakref.ref(e))
        return e
    sw = E.SwitchEngine(make_cpu, min_cos=0.98, max_pair_diff=0.03)
    sw.embed(["warm up"])
    acc = _Eng()
    assert sw.upgrade("coreml", lambda: acc) is True and sw.backend == "coreml"
    gc.collect()
    assert made[0]() is None            # no reference left anywhere: the session's memory goes back
    acc.fail = True
    out = sw.embed(["x", "y"])
    assert out.shape == (2, 2) and sw.backend == "cpu" and len(made) == 2 and made[1]() is not None
