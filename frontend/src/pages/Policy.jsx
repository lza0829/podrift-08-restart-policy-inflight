import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Policy() {
  const [p, setP] = useState(null);
  const [flips, setFlips] = useState([]);
  const load = () => { api.policy().then(setP); api.flips().then(setFlips); };
  useEffect(() => { load(); }, []);
  if (!p) return null;
  return (
    <>
      <div className="hero">
        <h1>重启策</h1>
        <p>失败重启 / 永不 / 总是。定臂「锁定当下」：在途启停单只认开单时锁定的拨杆戳，翻拨杆不改写在途单；翻转全部留痕可重放。</p>
      </div>
      <div className="panel">
        <p>当前模式：<strong>{p.mode}</strong> · 退避 {p.backoff_sec}s</p>
        <div className="row-actions">
          {["失败重启", "永不", "总是"].map((m) => (
            <button key={m} className="btn" onClick={() => api.setPolicy({ mode: m }).then(load)}>{m}</button>
          ))}
        </div>
      </div>
      <div className="panel">
        <table>
          <thead><tr><th>#</th><th>旧模式</th><th>新模式</th><th>退避</th><th>在途不跟随</th><th>时间</th></tr></thead>
          <tbody>
            {flips.map((f) => (
              <tr key={f.id}>
                <td>{f.id}</td>
                <td>{f.old_mode}</td>
                <td>{f.new_mode}</td>
                <td>{f.backoff_sec}s</td>
                <td>{f.inflight_ids || "无"}</td>
                <td>{f.at}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
