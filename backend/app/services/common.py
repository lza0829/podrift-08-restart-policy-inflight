from __future__ import annotations
from datetime import datetime, timezone

# 定臂：锁定当下。在途启停单以开单瞬间锁定的重启策为准；
# 事后翻拨杆不改写在途单裁决，对读屏跟随格只跟锁定模式戳。
ARM_LOCK_AT_START = "锁定当下"
# 跟新拨杆（另一臂）——本实现不采用；列出仅为让两臂结论在夹具里分开验。
ARM_FOLLOW_LATEST = "跟新拨杆"
ARM = ARM_LOCK_AT_START

# 触发重启处置（跟随单）的拨杆模式：探针红时按锁定戳裁决
RESTART_ON_UNHEALTHY = ("失败重启", "总是")


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def row_dict(row) -> dict:
    return dict(row) if row is not None else {}


def rows(cur) -> list[dict]:
    return [dict(r) for r in cur.fetchall()]


def lock_stamp(policy: dict, at: str) -> dict:
    """开单当下从拨杆行取锁定戳（同事务内调用，保证同笔收束）。"""
    return {
        "locked_mode": policy["mode"],
        "locked_backoff_sec": int(policy["backoff_sec"]),
        "locked_at": at,
        "follow_mode": ARM,
    }


def follow_cell(order: dict | None, policy: dict) -> dict:
    """对读屏跟随格 / 舱体旁听格：由落库列纯函数推出，可重放。

    order 为该舱最近一张启停单；仅「启动中」的在途单呈现锁定戳。
    锁定模式与当前拨杆不一致是在途期的合法分叉，收口即收敛，不留长期双观感。
    """
    current = policy.get("mode")
    if not order or order.get("status") != "启动中" or not order.get("locked_mode"):
        return {
            "跟随模式": "—",
            "在途单": None,
            "锁定模式戳": None,
            "当前拨杆": current,
            "观感": "一致",
        }
    stamp = f"{order['locked_mode']}@{order['locked_at']}"
    return {
        "跟随模式": order.get("follow_mode") or ARM,
        "在途单": order["id"],
        "锁定模式戳": stamp,
        "当前拨杆": current,
        "观感": "一致" if order["locked_mode"] == current else "在途锁定",
    }


def replay_follow(order: dict, policy: dict, flips: list[dict]) -> dict:
    """跟随重放：从锁定戳 + 翻转记录重推在途单该跟哪根拨杆。

    锁定臂下结论恒为锁定模式；翻转记录逐条列出但不跟随，留可核痕迹。
    """
    locked = {
        "mode": order.get("locked_mode"),
        "backoff_sec": order.get("locked_backoff_sec"),
        "at": order.get("locked_at"),
    }
    after = [f for f in flips if locked["at"] and f["at"] >= locked["at"]]
    verdict = order.get("verdict_mode")
    return {
        "单": order["id"],
        "臂": ARM,
        "锁定模式戳": locked,
        "翻转记录": after,
        "重放结论": {
            "跟随模式": order.get("follow_mode") or ARM,
            "有效模式": locked["mode"],
            "跟新拨杆": False,
        },
        "收口裁决": verdict,
        "裁决与重放一致": (verdict == locked["mode"]) if verdict else None,
    }
