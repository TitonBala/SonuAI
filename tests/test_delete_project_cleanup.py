"""delete_project must also remove the workspace folder (no orphans),
while refusing to touch shared roots."""

import projects


def _fake_store(monkeypatch, home):
    monkeypatch.setenv("HOME", str(home))
    store: list[dict] = []

    def fake_load(path=None):
        return list(store)

    def fake_save(items, path=None):
        store.clear()
        store.extend(items)
        return []

    monkeypatch.setattr(projects, "load_projects", fake_load)
    monkeypatch.setattr(projects, "save_projects", fake_save)
    return store


def test_delete_project_removes_registry_and_workspace(tmp_path, monkeypatch):
    home = tmp_path / "home"
    ws = home / "Desktop" / "Sonu Projects" / "demo-proj"
    ws.mkdir(parents=True)
    (ws / "file.txt").write_text("work", encoding="utf-8")
    store = _fake_store(monkeypatch, home)
    store.append({"id": "p1", "title": "Demo Proj", "workspace": str(ws)})

    errs = projects.delete_project("p1")

    assert errs == []
    assert store == []
    assert not ws.exists()


def test_delete_project_refuses_shared_root(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "Desktop").mkdir(parents=True)
    store = _fake_store(monkeypatch, home)
    store.append({"id": "p2", "title": "Keep Me", "workspace": str(home)})

    errs = projects.delete_project("p2")

    assert store == []  # registry removal still happens
    assert errs and "Refused" in errs[0]
    assert home.exists()  # shared root untouched


def test_remove_workspace_unknown_record_is_noop(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    assert projects._remove_project_workspace({"workspace": "", "title": ""}) == []
    assert projects._remove_project_workspace("not-a-dict") == []
