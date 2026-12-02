import pytest
from fastapi.testclient import TestClient

from voicebook import emotions, hotkeys
from voicebook.server import create_app
from voicebook.voices.store import Store


@pytest.mark.parametrize("raw,expected", [
    ("Shift+Ctrl+Digit1", "Ctrl+Shift+1"),
    ("ControlLeft+AltRight+KeyK", "Ctrl+Alt+K"),
    ("Alt+Numpad3", "Alt+Numpad3"),
    ("F13", "F13"),
    ("Numpad7", "Numpad7"),
    ("Ctrl+Shift+Alt+f5", "Ctrl+Alt+Shift+F5"),
    ("Meta+Ctrl+KeyQ", "Ctrl+Win+Q"),
])
def test_normalize(raw, expected):
    assert hotkeys.normalize(raw) == expected


@pytest.mark.parametrize("bad", ["KeyA", "Digit1", "Shift+KeyA", "Alt+F4", "Ctrl+KeyC", "Ctrl+Shift", "", "Ctrl+A+B"])
def test_rejects(bad):
    with pytest.raises(hotkeys.HotkeyError):
        hotkeys.normalize(bad)


def test_to_vk():
    assert hotkeys.to_vk("Ctrl+Shift+1") == (0x2 | 0x4, 0x31)
    assert hotkeys.to_vk("Alt+Numpad3") == (0x1, 0x63)


def test_hotkey_api_conflict(tmp_path):
    c = TestClient(create_app(Store(tmp_path / "db.json"), autostart=False))
    a = c.post("/api/phrases", json={"text": "eins"}).json()
    b = c.post("/api/phrases", json={"text": "zwei"}).json()
    assert c.patch(f"/api/phrases/{a['id']}", json={"hotkey": "Shift+Ctrl+Digit1"}).json()["hotkey"] == "Ctrl+Shift+1"
    r = c.patch(f"/api/phrases/{b['id']}", json={"hotkey": "Ctrl+Shift+Digit1"})
    assert r.status_code == 409 and "eins" in r.json()["detail"]
    assert c.patch(f"/api/phrases/{b['id']}", json={"hotkey": "KeyA"}).status_code == 400
    assert c.patch(f"/api/phrases/{a['id']}", json={"hotkey": None}).json()["hotkey"] is None
    assert c.post("/api/hotkeys/check", json={"hotkey": "Alt+F4"}).status_code == 400


def clip(emo, dur, auto=True, score=0.8):
    return {"start": 0, "end": dur, "text": "x", "emotion_auto": emo if auto else None,
            "emotion_score": score, "emotion": None if auto else emo}


def test_pick_reference():
    clips = [clip("neutral", 7), clip("happy", 2), clip("happy", 8), clip("angry", 30)]
    ref, exact = emotions.pick_reference(clips, "happy")
    assert exact and ref is clips[2]  # 8 s schlägt 2 s
    ref, exact = emotions.pick_reference(clips, "sad")
    assert not exact and ref is clips[0]  # Rückfall auf neutral
    assert emotions.pick_reference([], "happy") == (None, False)


def test_manual_emotion_overrides_auto(tmp_path):
    c = TestClient(create_app(Store(tmp_path / "db.json"), autostart=False))
    v = c.post("/api/voices/demo").json()
    assert v["emotions"] == {"neutral": 2, "happy": 1, "angry": 1}
    v = c.patch(f"/api/voices/{v['id']}/clips/0", json={"emotion": "sad"}).json()
    assert v["clips"][0]["emotion_effective"] == "sad" and v["emotions"]["sad"] == 1
    v = c.patch(f"/api/voices/{v['id']}/clips/0", json={"emotion": None}).json()
    assert v["clips"][0]["emotion_effective"] == "neutral"
    assert c.patch(f"/api/voices/{v['id']}/clips/0", json={"emotion": "wut"}).status_code == 400

    p = c.post("/api/phrases", json={"text": "Na toll", "voice_id": v["id"], "emotion": "angry"}).json()
    ref = c.get(f"/api/phrases/{p['id']}/reference").json()
    assert ref["exact"] and ref["emotion"] == "angry"
    c.patch(f"/api/phrases/{p['id']}", json={"emotion": "fearful"})
    ref = c.get(f"/api/phrases/{p['id']}/reference").json()
    assert not ref["exact"] and ref["emotion"] == "neutral"


def test_fallback_chain():
    assert emotions.fallback_chain("annoyed") == ["annoyed", "angry", "neutral"]
    assert emotions.fallback_chain("happy") == ["happy", "neutral"]
    assert emotions.fallback_chain(None) == ["neutral"]
    clips = [clip("neutral", 7), clip("angry", 8)]
    ref, exact = emotions.pick_reference(clips, "annoyed")
    assert ref is clips[1] and not exact  # genervt -> wütend
    clips.append(clip("annoyed", 6, auto=False))
    ref, exact = emotions.pick_reference(clips, "annoyed")
    assert ref is clips[2] and exact


def test_custom_emotions(tmp_path):
    c = TestClient(create_app(Store(tmp_path / "db.json"), autostart=False))
    ids = {e["id"] for e in c.get("/api/emotions").json()}
    assert {"neutral", "annoyed", "sarcastic", "laughing"} <= ids
    e = c.post("/api/emotions", json={"label": "Beleidigt", "emoji": "😾", "fallback": "sad"}).json()
    assert e["custom"] and e["fallback"] == "sad"
    assert c.post("/api/emotions", json={"label": "beleidigt"}).status_code == 409
    assert c.post("/api/emotions", json={"label": "X", "fallback": "annoyed"}).status_code == 400

    v = c.post("/api/voices/demo").json()
    c.patch(f"/api/voices/{v['id']}/clips/0", json={"emotion": e["id"]})
    p = c.post("/api/phrases", json={"text": "Pff", "voice_id": v["id"], "emotion": e["id"]}).json()
    assert c.get(f"/api/phrases/{p['id']}/reference").json()["exact"]

    assert c.delete(f"/api/emotions/{e['id']}").status_code == 200
    assert c.delete("/api/emotions/annoyed").status_code == 404  # eingebaute bleiben
    assert c.get("/api/voices").json()[0]["clips"][0]["emotion"] is None
    assert c.get("/api/phrases").json()[0]["emotion"] == "neutral"
