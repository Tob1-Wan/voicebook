"""Leere Stimmen-Ordner dürfen nicht liegen bleiben."""

from voicebook import paths
from voicebook.voices.store import Store, prune_empty_voice_dirs


def _voice_with_clips(db: Store, n: int = 2, recording: str = "rec.wav") -> str:
    vid = db.add_voice(embedding=[0.0], embedding_n=1)["id"]
    for k in range(n):
        rel = f"{vid}/clip_{k}.wav"
        (paths.VOICES_DIR / vid).mkdir(parents=True, exist_ok=True)
        (paths.VOICES_DIR / rel).write_bytes(b"RIFF")
        db.add_clip(vid, {"file": rel, "recording": recording})
    return vid


def test_delete_voice_removes_folder():
    db = Store()
    vid = _voice_with_clips(db)
    assert db.delete_voice(vid)
    assert not (paths.VOICES_DIR / vid).exists()
    assert paths.VOICES_DIR.is_dir()


def test_delete_last_clip_removes_folder():
    db = Store()
    vid = _voice_with_clips(db, n=2)
    db.delete_clip(vid, 0)
    assert (paths.VOICES_DIR / vid).is_dir()  # noch ein Clip drin
    db.delete_clip(vid, 0)
    assert not (paths.VOICES_DIR / vid).exists()
    assert db.get_voice(vid) is not None  # Stimme selbst bleibt


def test_merged_clips_keep_source_folder_until_empty():
    db = Store()
    a, b = _voice_with_clips(db, n=1), _voice_with_clips(db, n=1)
    db.merge_voices(a, b)  # Clip von b liegt weiter in b/
    assert (paths.VOICES_DIR / b).is_dir()
    assert db.delete_voice(a)
    assert not (paths.VOICES_DIR / a).exists() and not (paths.VOICES_DIR / b).exists()


def test_reanalysis_removes_folder_of_dropped_voice():
    db = Store()
    vid = _voice_with_clips(db, recording="x.wav")
    db.remove_recording_clips("x.wav")
    assert db.get_voice(vid) is None
    assert not (paths.VOICES_DIR / vid).exists()


def test_prune_on_start_keeps_non_empty():
    (paths.VOICES_DIR / "leer1").mkdir()
    (paths.VOICES_DIR / "leer2" / "unter").mkdir(parents=True)
    (paths.VOICES_DIR / "voll").mkdir()
    (paths.VOICES_DIR / "voll" / "a.wav").write_bytes(b"RIFF")
    assert prune_empty_voice_dirs() == 3
    assert sorted(p.name for p in paths.VOICES_DIR.iterdir()) == ["voll"]


def test_server_start_prunes_and_api_delete(tmp_path):
    from fastapi.testclient import TestClient
    from voicebook.server import create_app

    (paths.VOICES_DIR / "altlast").mkdir()
    db = Store()
    vid = _voice_with_clips(db)
    client = TestClient(create_app(store=db, autostart=False))
    assert not (paths.VOICES_DIR / "altlast").exists()
    assert client.delete(f"/api/voices/{vid}").json() == {"ok": True}
    assert not (paths.VOICES_DIR / vid).exists()
