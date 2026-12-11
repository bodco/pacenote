"""PB-191: `lt index` never tells a person to use Terminal, names the server it really used, and a missing Python
package (components still installing) is one clear Settings > Components line, not 'No module named numpy'."""
import importlib.machinery
import importlib.util
import sys
import types
import urllib.error
from pathlib import Path

import pytest

LT = Path(__file__).resolve().parents[3] / "recorder" / "bin" / "lt"
SEM = Path(__file__).resolve().parents[3] / "recorder" / "src" / "semantic.py"


def load_lt():
    loader = importlib.machinery.SourceFileLoader("lt_pb191", str(LT))
    spec = importlib.util.spec_from_loader("lt_pb191", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def no_terminal(text):
    low = text.lower()
    return all(bad not in low for bad in ("terminal", "ollama pull", "ollama serve", "no module named"))


def test_missing_package_is_a_components_line(tmp_path, monkeypatch):
    lt = load_lt()
    monkeypatch.setattr(sys, "path", list(sys.path))   # semantic_mod() puts the fake src first
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "semantic.py").write_text("import numpy_missing_pb191\n", encoding="utf-8")
    monkeypatch.setattr(lt, "ROOT", tmp_path)
    monkeypatch.delitem(sys.modules, "semantic", raising=False)
    with pytest.raises(lt.LtError) as e:
        lt.semantic_mod()
    text = str(e.value)
    assert "Settings > Components" in text
    assert no_terminal(text), text


class FakeClient:
    def __init__(self, url, model, timeout=None, keep_alive=None):
        self.url, self.model = url, model

    def health(self, force=False):
        return False, "model bge-m3 is not installed"


def fake_semantic():
    return types.SimpleNamespace(DEFAULT_URL="http://127.0.0.1:11434", DEFAULT_MODEL="bge-m3", OllamaClient=FakeClient)


@pytest.mark.parametrize("url", ["http://127.0.0.1:11434", "http://127.0.0.1:11435"])
def test_unavailable_server_message_names_the_used_url_and_has_no_terminal(tmp_path, monkeypatch, url):
    lt = load_lt()
    monkeypatch.setattr(lt, "semantic_mod", fake_semantic)
    monkeypatch.setattr(lt, "tool_cfg", lambda: {"ollama_url": url})
    monkeypatch.delenv("LT_OLLAMA_URL", raising=False)
    with pytest.raises(lt.LtError) as e:
        lt.cmd_index([str(tmp_path)])
    text = str(e.value)
    assert url.rsplit(":", 1)[1] in text, text            # the port actually used
    other = "11434" if url.endswith("11435") else "11435"
    assert other not in text, text                         # never the other install's port
    assert "Settings > Components" in text
    assert no_terminal(text), text


def test_semantic_reasons_do_not_send_a_person_to_terminal():
    spec = importlib.util.spec_from_file_location("semantic_pb191", SEM)
    S = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(S)
    c = S.OllamaClient(url="http://127.0.0.1:11434", model="bge-m3", timeout=1.0)
    c._req = lambda *a, **k: {"models": []}
    ok, reason = c._probe()
    assert not ok and no_terminal(reason) and "Settings > Components" in reason, reason

    c2 = S.OllamaClient(url="http://127.0.0.1:11434", model="bge-m3", timeout=1.0)

    class Op:
        def open(self, *a, **k):
            raise urllib.error.URLError(ConnectionRefusedError("refused"))
    c2._opener = Op()
    with pytest.raises(S.SemanticError) as e:
        c2._req_once("/api/tags", None, 1.0)
    assert no_terminal(e.value.reason) and "11434" in e.value.reason, e.value.reason
