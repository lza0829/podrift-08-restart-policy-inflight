import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Align() {
  const [data, setData] = useState(null);
  useEffect(() => { api.align().then(setData); }, []);
  if (!data) return null;
  return (
    <>
      <div className="hero">
        <h1>对读屏</h1>
        <p>启停结果、探针色、镜像拉取态同屏投影。跟随格跟锁定模式戳：在途单只认开单当下锁定的重启策，收口后观感收敛。</p>
      </div>
      <div className="panel">
        <table>
          <thead>
            <tr><th>舱</th><th>运行</th><th>探针</th><th>镜像</th><th>最近启停</th><th>跟随格</th></tr>
          </thead>
          <tbody>
            {data["舱体投影"].map((r) => (
              <tr key={r.id}>
                <td>{r.name}</td>
                <td>{r.run_state}</td>
                <td>{r.probe_color} · {r.fail_streak}</td>
                <td>{r.pull_state}</td>
                <td>{r.last_order_status || "—"} {r.last_order_note || ""}{r.last_order_verdict_mode ? `（裁决 ${r.last_order_verdict_mode}）` : ""}</td>
                <td>
                  {r["跟随格"].在途单 ? (
                    <span className={`tag ${r["跟随格"].观感 === "一致" ? "ok" : "warn"}`}>
                      {r["跟随格"].跟随模式} · 锁 {r["跟随格"].锁定模式戳} · 杆 {r["跟随格"].当前拨杆}
                    </span>
                  ) : "—"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
