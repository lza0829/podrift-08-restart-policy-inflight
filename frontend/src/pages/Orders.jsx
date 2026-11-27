import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Orders() {
  const [pods, setPods] = useState([]);
  const [orders, setOrders] = useState([]);
  const load = () => Promise.all([api.pods(), api.orders()]).then(([p, o]) => { setPods(p); setOrders(o); });
  useEffect(() => { load(); }, []);
  const act = (podId, action) => api.createOrder({ pod_id: podId, action }).then(load);
  const close = (id) => api.closeOrder(id).then(load);
  return (
    <>
      <div className="hero">
        <h1>启停单</h1>
        <p>启动单开单即在途（启动中），锁定开单当下的重启策戳；收口裁决只认锁定戳，事后翻拨杆不偷改。</p>
      </div>
      <div className="panel">
        <div className="row-actions">
          {pods.map((p) => (
            <span key={p.id}>
              <strong>{p.name}</strong>{" "}
              <button className="btn" onClick={() => act(p.id, "启动")}>启动</button>
              <button className="btn" onClick={() => act(p.id, "停止")}>停止</button>
            </span>
          ))}
        </div>
      </div>
      <div className="panel">
        <table>
          <thead>
            <tr><th>ID</th><th>舱</th><th>动作</th><th>状态</th><th>锁定模式戳</th><th>裁决模式</th><th>说明</th><th>时间</th><th></th></tr>
          </thead>
          <tbody>
            {orders.map((o) => (
              <tr key={o.id}>
                <td>{o.id}</td>
                <td>{o.pod_id}</td>
                <td>{o.action}</td>
                <td><span className={`tag ${o.status === "已完成" ? "ok" : o.status === "失败" ? "bad" : "warn"}`}>{o.status}</span></td>
                <td>{o.locked_mode ? `${o.locked_mode}@${o.locked_at}` : "—"}</td>
                <td>{o.verdict_mode || "—"}</td>
                <td>{o.note}{o.follow_of ? `（随单${o.follow_of}）` : ""}</td>
                <td>{o.created_at}</td>
                <td>{o.status === "启动中" && <button className="btn" onClick={() => close(o.id)}>收口</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
