from __future__ import annotations
from fastapi import APIRouter
from app.db import db
from app.services.common import follow_cell, rows

router = APIRouter(tags=["对读屏"])


@router.get("/对读")
def align_view():
    with db() as conn:
        pods = rows(
            conn.execute(
                """
                SELECT p.id, p.name, p.run_state, pr.color AS probe_color, pr.fail_streak,
                       i.pull_state, o.status AS last_order_status, o.note AS last_order_note,
                       o.locked_mode AS last_order_locked_mode,
                       o.verdict_mode AS last_order_verdict_mode
                FROM pods p
                LEFT JOIN probes pr ON pr.pod_id = p.id
                LEFT JOIN images i ON i.id = p.image_id
                LEFT JOIN start_orders o ON o.id = (
                  SELECT MAX(id) FROM start_orders WHERE pod_id = p.id
                )
                ORDER BY p.id
                """
            )
        )
        policy = dict(conn.execute("SELECT * FROM restart_policy WHERE id=1").fetchone())
        # 跟随格：以在途单为源（与舱体旁听同一真源），纯函数可重放
        inflight = {
            o["pod_id"]: o
            for o in rows(conn.execute("SELECT * FROM start_orders WHERE status='启动中' ORDER BY id"))
        }
        for p in pods:
            p["跟随格"] = follow_cell(inflight.get(p["id"]), policy)
        quota = dict(conn.execute("SELECT * FROM quotas WHERE id=1").fetchone())
        return {"舱体投影": pods, "配额": quota, "重启策": policy}
