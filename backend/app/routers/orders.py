from __future__ import annotations
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.db import db
from app.services.common import (
    RESTART_ON_UNHEALTHY,
    ARM,
    lock_stamp,
    now_iso,
    replay_follow,
    rows,
)

router = APIRouter(tags=["启停单"])


class OrderIn(BaseModel):
    pod_id: int
    action: str  # 启动 | 停止
    target_image_id: int | None = None


def _insert_order(conn, pod_id, action, img_id, status, note, at, lock=None, follow_of=None):
    cur = conn.execute(
        """
        INSERT INTO start_orders(pod_id, action, target_image_id, status, note, created_at,
                                 locked_mode, locked_backoff_sec, locked_at, follow_mode,
                                 verdict_mode, closed_at, follow_of)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            pod_id, action, img_id, status, note, at,
            (lock or {}).get("locked_mode"),
            (lock or {}).get("locked_backoff_sec"),
            (lock or {}).get("locked_at"),
            (lock or {}).get("follow_mode"),
            (lock or {}).get("locked_mode") if status != "启动中" else None,
            at if status != "启动中" else None,
            follow_of,
        ),
    )
    return cur.lastrowid


def _event(conn, kind, ref, detail, at):
    conn.execute(
        "INSERT INTO events(kind, ref, detail, at) VALUES (?,?,?,?)",
        (kind, str(ref), detail, at),
    )


@router.get("/启停单")
def list_orders():
    with db() as conn:
        return rows(conn.execute("SELECT * FROM start_orders ORDER BY id DESC"))


@router.post("/启停单")
def create_order(body: OrderIn):
    with db() as conn:
        pod = conn.execute("SELECT * FROM pods WHERE id=?", (body.pod_id,)).fetchone()
        if not pod:
            return {"错误": "舱体不存在"}
        img_id = body.target_image_id or pod["image_id"]
        action = (body.action or "").strip()
        at = now_iso()
        # 开单当下锁定拨杆戳：在途期间裁决只认此戳，事后翻拨杆不偷改
        policy = conn.execute("SELECT * FROM restart_policy WHERE id=1").fetchone()
        lock = lock_stamp(dict(policy), at)
        if action in ("启动", "start", "Start"):
            img = conn.execute("SELECT * FROM images WHERE id=?", (img_id,)).fetchone()
            if not img or img["pull_state"] != "已就绪":
                oid = _insert_order(conn, body.pod_id, "启动", img_id, "失败", "镜像未就绪", at, lock)
                _event(conn, "启停单", oid, f"启动 → 失败 镜像未就绪（锁定 {lock['locked_mode']}）", at)
                return {"id": oid, "status": "失败", "note": "镜像未就绪"}
            q = conn.execute("SELECT * FROM quotas WHERE id=1").fetchone()
            need_cpu = float(pod["cpu_quota"])
            need_mem = int(pod["mem_quota_mb"])
            if float(q["cpu_used"]) + need_cpu > float(q["cpu_limit"]) or int(q["mem_used_mb"]) + need_mem > int(q["mem_limit_mb"]):
                oid = _insert_order(conn, body.pod_id, "启动", img_id, "失败", "配额不足", at, lock)
                _event(conn, "启停单", oid, f"启动 → 失败 配额不足（锁定 {lock['locked_mode']}）", at)
                return {"id": oid, "status": "失败", "note": "配额不足"}
            # 受理为在途单：预留配额、舱体转启动中，等待收口
            conn.execute(
                "UPDATE quotas SET cpu_used=cpu_used+?, mem_used_mb=mem_used_mb+? WHERE id=1",
                (need_cpu, need_mem),
            )
            conn.execute("UPDATE pods SET run_state=?, image_id=? WHERE id=?", ("启动中", img_id, body.pod_id))
            oid = _insert_order(conn, body.pod_id, "启动", img_id, "启动中", "在途·待收口", at, lock)
            _event(
                conn, "启停单", oid,
                f"启动 → 启动中 锁定重启策 {lock['locked_mode']}（退避 {lock['locked_backoff_sec']}s）@{at}",
                at,
            )
            return {"id": oid, "status": "启动中", "note": "在途·待收口", "锁定模式": lock["locked_mode"]}
        elif action in ("停止", "stop", "Stop"):
            # 铜钮路径维持同步收口；与启动按钮抢点另题，此处不扩
            if pod["run_state"] == "运行中":
                conn.execute("UPDATE pods SET run_state=? WHERE id=?", ("已停止", body.pod_id))
                conn.execute(
                    "UPDATE quotas SET cpu_used=MAX(0, cpu_used-?), mem_used_mb=MAX(0, mem_used_mb-?) WHERE id=1",
                    (float(pod["cpu_quota"]), int(pod["mem_quota_mb"])),
                )
            oid = _insert_order(conn, body.pod_id, "停止", img_id, "已完成", "停止成功", at)
            _event(conn, "启停单", oid, "停止 → 已完成 停止成功", at)
            return {"id": oid, "status": "已完成", "note": "停止成功"}
        else:
            oid = _insert_order(conn, body.pod_id, action, img_id, "失败", f"未知动作:{action}", at)
            _event(conn, "启停单", oid, f"{action} → 失败 未知动作", at)
            return {"id": oid, "status": "失败", "note": f"未知动作:{action}"}


@router.post("/启停单/{order_id}/收口")
def close_order(order_id: int):
    """在途单收口：裁决只认锁定戳，与翻拨杆并发时凭 IMMEDIATE 事务同笔收束。"""
    with db() as conn:
        order = conn.execute("SELECT * FROM start_orders WHERE id=?", (order_id,)).fetchone()
        if not order:
            return {"错误": "启停单不存在"}
        if order["status"] != "启动中":
            return {"错误": f"启停单不在途（{order['status']}），重复收口拒绝"}
        if order["action"] != "启动":
            return {"错误": "仅启动单有在途收口"}
        at = now_iso()
        locked = order["locked_mode"]
        # 先落裁决戳，再动舱体：任一步失败整笔回滚，不留半截脏跟随
        conn.execute(
            "UPDATE start_orders SET status=?, note=?, verdict_mode=?, closed_at=? WHERE id=?",
            ("已完成", "启动成功", locked, at, order_id),
        )
        cur = conn.execute("UPDATE pods SET run_state=? WHERE id=?", ("运行中", order["pod_id"]))
        if cur.rowcount == 0:
            raise HTTPException(status_code=409, detail="舱体在收口中途失踪，整笔回滚")
        _event(conn, "启停单", order_id, f"启动中 → 已完成 裁决按锁定 {locked}", at)
        # 重启处置：探针红时按锁定戳裁决是否再开跟随单（拨杆的真实语义，非标签）
        probe = conn.execute("SELECT * FROM probes WHERE pod_id=?", (order["pod_id"],)).fetchone()
        follow_id = None
        if probe and probe["color"] == "红" and locked in RESTART_ON_UNHEALTHY:
            policy = conn.execute("SELECT * FROM restart_policy WHERE id=1").fetchone()
            follow_lock = lock_stamp(dict(policy), at)
            conn.execute("UPDATE pods SET run_state=? WHERE id=?", ("启动中", order["pod_id"]))
            follow_id = _insert_order(
                conn, order["pod_id"], "启动", order["target_image_id"],
                "启动中", f"重启处置·随单{order_id}（锁定 {locked}）", at,
                follow_lock, follow_of=order_id,
            )
            _event(
                conn, "重启处置", follow_id,
                f"单{order_id} 探针红，按锁定 {locked} 再开启动（新单锁 {follow_lock['locked_mode']}）",
                at,
            )
        return {"id": order_id, "status": "已完成", "裁决模式": locked, "跟随单": follow_id}


@router.get("/启停单/{order_id}/跟随重放")
def replay_order_follow(order_id: int):
    """重放在途/已收口单该跟哪根拨杆：纯由落库列与翻转记录推出，可反复核验。"""
    with db() as conn:
        order = conn.execute("SELECT * FROM start_orders WHERE id=?", (order_id,)).fetchone()
        if not order:
            return {"错误": "启停单不存在"}
        policy = dict(conn.execute("SELECT * FROM restart_policy WHERE id=1").fetchone())
        flips = rows(conn.execute("SELECT * FROM policy_flips ORDER BY id"))
        out = replay_follow(dict(order), policy, flips)
        out["当前拨杆"] = policy["mode"]
        return out
