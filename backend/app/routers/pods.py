from __future__ import annotations
from fastapi import APIRouter
from app.db import db
from app.services.common import follow_cell, rows

router = APIRouter(tags=["舱体"])


@router.get("/舱体")
def list_pods():
    with db() as conn:
        pods = rows(
            conn.execute(
                """
                SELECT p.*, i.name AS image_name, i.tag AS image_tag, i.pull_state,
                       pr.color AS probe_color, pr.fail_streak
                FROM pods p
                LEFT JOIN images i ON i.id = p.image_id
                LEFT JOIN probes pr ON pr.pod_id = p.id
                ORDER BY p.id
                """
            )
        )
        # 舱体旁听：与对读屏同一跟随格真源，在途单只认锁定戳
        policy = dict(conn.execute("SELECT * FROM restart_policy WHERE id=1").fetchone())
        inflight = {
            o["pod_id"]: o
            for o in rows(conn.execute("SELECT * FROM start_orders WHERE status='启动中' ORDER BY id"))
        }
        for p in pods:
            p["旁听"] = follow_cell(inflight.get(p["id"]), policy)
        return pods
