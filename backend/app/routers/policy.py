from __future__ import annotations
from fastapi import APIRouter
from pydantic import BaseModel
from app.db import db
from app.services.common import ARM, now_iso, row_dict, rows

router = APIRouter(tags=["重启策"])


class PolicyIn(BaseModel):
    mode: str
    backoff_sec: int | None = None


@router.get("/重启策")
def get_policy():
    with db() as conn:
        return row_dict(conn.execute("SELECT * FROM restart_policy WHERE id=1").fetchone())


@router.get("/重启策/翻转记录")
def list_flips():
    with db() as conn:
        return rows(conn.execute("SELECT * FROM policy_flips ORDER BY id DESC"))


@router.post("/重启策")
def set_policy(body: PolicyIn):
    """翻拨杆：与在途单同笔收束——同事务快照在途单清单入翻转记录。

    锁定臂下在途单不被改写，翻转记录即「未跟随」的可核痕迹。
    """
    with db() as conn:
        cur = conn.execute("SELECT * FROM restart_policy WHERE id=1").fetchone()
        old_mode = cur["mode"]
        backoff = body.backoff_sec if body.backoff_sec is not None else int(cur["backoff_sec"])
        at = now_iso()
        inflight = rows(
            conn.execute("SELECT id, locked_mode FROM start_orders WHERE status='启动中' ORDER BY id")
        )
        conn.execute(
            "UPDATE restart_policy SET mode=?, backoff_sec=? WHERE id=1",
            (body.mode, backoff),
        )
        flip_id = conn.execute(
            "INSERT INTO policy_flips(old_mode, new_mode, backoff_sec, inflight_ids, at) VALUES (?,?,?,?,?)",
            (old_mode, body.mode, backoff, ",".join(str(o["id"]) for o in inflight), at),
        ).lastrowid
        kept = "、".join(f"单{o['id']}锁{o['locked_mode']}" for o in inflight) or "无"
        conn.execute(
            "INSERT INTO events(kind, ref, detail, at) VALUES (?,?,?,?)",
            ("重启策", str(flip_id), f"拨杆 {old_mode} → {body.mode}；在途 {kept} 按{ARM}不跟随", at),
        )
        return {"ok": True, "翻转号": flip_id, "在途不跟随": [o["id"] for o in inflight]}
