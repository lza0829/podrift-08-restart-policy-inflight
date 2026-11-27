from __future__ import annotations
import sqlite3
import threading

from app.config import DB_PATH

# 定臂：锁定当下。以下夹具全部按此臂验结论；凡「拨杆已翻、在途单仍按旧模式收口」
# 的场景，锁定臂结论=旧模式，跟新臂结论=新模式，两臂在此分开验。


def _open_start(client, pod_id=1):
    r = client.post("/api/启停单", json={"pod_id": pod_id, "action": "启动"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "启动中", body
    return body["id"]


def _order(client, oid):
    return next(o for o in client.get("/api/启停单").json() if o["id"] == oid)


def _align_pod(client, pod_id=1):
    data = client.get("/api/对读").json()
    return next(p for p in data["舱体投影"] if p["id"] == pod_id), data


def _pod_view(client, pod_id=1):
    return next(p for p in client.get("/api/舱体").json() if p["id"] == pod_id)


def test_启动中翻拨杆_在途单跟锁定戳不跟新(client):
    """核验主流程：先开启动再翻拨杆，对读屏跟随格与锁定模式戳对照，两臂不得混站。"""
    oid = _open_start(client)
    flip = client.post("/api/重启策", json={"mode": "永不"}).json()
    assert flip["ok"] and oid in flip["在途不跟随"]

    o = _order(client, oid)
    assert o["status"] == "启动中"
    assert o["locked_mode"] == "失败重启"          # 锁定当下（开单时拨杆）
    assert o["follow_mode"] == "锁定当下"
    assert o["verdict_mode"] is None              # 未收口无裁决

    pod, data = _align_pod(client)
    cell = pod["跟随格"]
    assert data["重启策"]["mode"] == "永不"        # 拨杆已翻
    assert cell["在途单"] == oid
    assert cell["跟随模式"] == "锁定当下"
    assert cell["锁定模式戳"].startswith("失败重启@")
    assert cell["当前拨杆"] == "永不"
    assert cell["观感"] == "在途锁定"              # 在途期合法分叉，非长期双观感

    # 舱体旁听与对读屏同一真源
    assert _pod_view(client)["旁听"] == cell

    # 翻转记录留痕：在途单快照在案
    flips = client.get("/api/重启策/翻转记录").json()
    assert len(flips) == 1 and flips[0]["old_mode"] == "失败重启" and flips[0]["new_mode"] == "永不"
    assert flips[0]["inflight_ids"] == str(oid)


def test_先翻拨杆再收口_两臂结论分开验(client):
    """拨杆已翻、在途单仍按旧模式收口：锁定臂裁决=旧模式，且重启处置按旧模式执行。"""
    client.post("/api/探针/1", json={"color": "红", "fail_streak": 3})
    client.post("/api/重启策", json={"mode": "总是"})
    oid = _open_start(client)                      # 锁定「总是」
    client.post("/api/重启策", json={"mode": "永不"})  # 拨杆翻走

    r = client.post(f"/api/启停单/{oid}/收口").json()
    assert r["裁决模式"] == "总是"                  # 锁定臂：非「永不」（跟新臂结论）
    follow_id = r["跟随单"]
    assert follow_id is not None                   # 锁定「总是」→ 探针红触发重启处置
    follow = _order(client, follow_id)
    assert follow["follow_of"] == oid
    assert follow["locked_mode"] == "永不"          # 跟随单新锁当下拨杆
    assert follow["status"] == "启动中"

    # 镜像场景：锁定「永不」翻到「总是」，收口不得触发处置
    client.post("/api/探针/1", json={"color": "红", "fail_streak": 4})
    r2 = client.post(f"/api/启停单/{follow_id}/收口").json()
    assert r2["裁决模式"] == "永不"
    assert r2["跟随单"] is None                    # 跟新臂此处会再开单——两臂由此分开

    replay = client.get(f"/api/启停单/{oid}/跟随重放").json()
    assert replay["收口裁决"] == "总是"
    assert replay["裁决与重放一致"] is True
    kinds = [e["kind"] for e in client.get("/api/事件").json()]
    assert "重启处置" in kinds


def test_改拨杆与收口并发_同笔收束(client):
    """翻拨杆与收口并发：库内串行，裁决恒等于锁定戳，翻转链不断档，无半截态。"""
    oid = _open_start(client)                      # 锁定「失败重启」
    modes = ["永不", "总是", "失败重启"]
    flips_done, closes = [], []

    def flipper(n):
        for i in range(6):
            r = client.post("/api/重启策", json={"mode": modes[(i + n) % 3]})
            if r.json().get("ok"):
                flips_done.append(r.json()["翻转号"])

    def closer():
        for _ in range(3):
            closes.append(client.post(f"/api/启停单/{oid}/收口").json())

    threads = [threading.Thread(target=flipper, args=(n,)) for n in range(2)]
    threads += [threading.Thread(target=closer) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    done = [c for c in closes if c.get("status") == "已完成"]
    assert len(done) == 1                           # 收口恰一次，其余被拒
    assert all("错误" in c for c in closes if c not in done)

    o = _order(client, oid)
    assert o["status"] == "已完成"
    assert o["verdict_mode"] == "失败重启" == o["locked_mode"]   # 裁决只认锁定戳
    assert o["closed_at"] is not None

    flips = client.get("/api/重启策/翻转记录").json()
    assert len(flips) == len(flips_done)
    chain = sorted(flips, key=lambda f: f["id"])
    for prev, cur in zip(chain, chain[1:]):
        assert cur["old_mode"] == prev["new_mode"]  # 翻转链同笔收束、不断档
    assert client.get("/api/重启策").json()["mode"] == chain[-1]["new_mode"]

    replay = client.get(f"/api/启停单/{oid}/跟随重放").json()
    assert replay["裁决与重放一致"] is True


def test_半截脏跟随回滚(client):
    """收口中途舱体失踪：整笔回滚——裁决戳、跟随单、事件、配额不留半截。"""
    client.post("/api/探针/1", json={"color": "红", "fail_streak": 3})
    oid = _open_start(client)
    quota_after_open = client.get("/api/配额").json()["cpu_used"]
    client.post("/api/重启策", json={"mode": "总是"})
    events_before = len(client.get("/api/事件").json())

    # 注入故障：旁听侧把舱体摘除（绕过外键，模拟收口中途失踪）
    raw = sqlite3.connect(DB_PATH)
    raw.execute("PRAGMA foreign_keys = OFF")
    raw.execute("DELETE FROM pods WHERE id=1")
    raw.commit()
    raw.close()

    r = client.post(f"/api/启停单/{oid}/收口")
    assert r.status_code == 409

    o = _order(client, oid)
    assert o["status"] == "启动中"                  # 半截裁决已回滚
    assert o["verdict_mode"] is None
    assert o["closed_at"] is None
    assert all(not x["follow_of"] for x in client.get("/api/启停单").json())  # 无脏跟随单
    assert len(client.get("/api/事件").json()) == events_before               # 无脏事件
    assert client.get("/api/配额").json()["cpu_used"] == quota_after_open     # 预留不丢不重
    flips = client.get("/api/重启策/翻转记录").json()
    assert len(flips) == 1 and flips[0]["inflight_ids"] == str(oid)           # 翻转痕不受累


def test_跟随重放可反复核验且收口后观感收敛(client):
    oid = _open_start(client)
    client.post("/api/重启策", json={"mode": "永不"})
    r1 = client.get(f"/api/启停单/{oid}/跟随重放").json()
    r2 = client.get(f"/api/启停单/{oid}/跟随重放").json()
    assert r1 == r2                                 # 可重放：同态输入同态输出
    assert r1["臂"] == "锁定当下"
    assert r1["重放结论"]["有效模式"] == "失败重启"
    assert r1["重放结论"]["跟新拨杆"] is False
    assert [f["new_mode"] for f in r1["翻转记录"]] == ["永不"]

    client.post(f"/api/启停单/{oid}/收口")
    r3 = client.get(f"/api/启停单/{oid}/跟随重放").json()
    assert r3["收口裁决"] == "失败重启" and r3["裁决与重放一致"] is True

    # 收口后在途分叉消失：全舱观感一致，不留长期双观感
    _, data = _align_pod(client)
    assert all(p["跟随格"]["观感"] == "一致" for p in data["舱体投影"])
    assert all(p["旁听"]["观感"] == "一致" for p in client.get("/api/舱体").json())


def test_重复收口拒绝与旧路径回归(client):
    oid = _open_start(client)
    assert client.post(f"/api/启停单/{oid}/收口").json()["status"] == "已完成"
    assert "错误" in client.post(f"/api/启停单/{oid}/收口").json()

    # 镜像未就绪：开单即败，不进在途
    r = client.post("/api/启停单", json={"pod_id": 2, "action": "启动"}).json()
    assert r["status"] == "失败" and r["note"] == "镜像未就绪"
    # 停止仍同步收口
    r = client.post("/api/启停单", json={"pod_id": 1, "action": "停止"}).json()
    assert r["status"] == "已完成"
    # 未知动作
    assert client.post("/api/启停单", json={"pod_id": 1, "action": "重启"}).json()["status"] == "失败"
