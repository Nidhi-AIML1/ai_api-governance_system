import { useEffect, useMemo, useRef, useState } from "react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  LabelList,
  Pie,
  PieChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  Activity, AlertTriangle, Archive, BarChart3, Bot, Boxes, Brain, FileQuestion, FileText, Gauge, Globe,
  ChevronLeft, ChevronRight, Inbox, LayoutDashboard, Lightbulb, ListChecks, Lock, Network, Play, ScanSearch, Scale, Search,
  Send, ServerCrash, ShieldCheck, Sparkles, Wrench, X,
} from "lucide-react";
import { fmtAxis, fmtDateTime, num, parseUtc, pct } from "./api.js";

// ---- Yahan apna naam aur logo badlo (sirf ye 4 lines) ----
const APP_NAME = "Governance Engine";
const APP_TAGLINE = "API and microservice monitoring";
const MADE_BY = "Python FastAPI, scikit-learn, React";
const LOGO_IMAGE = ""; // jaise "/logo.png" (file frontend/public folder mein rakho). Khali chhodo to shield icon dikhega

const STATUS_COLORS = {
  Healthy: { fill: "var(--surface-success)", stroke: "var(--status-success)" },
  Warning: { fill: "var(--surface-warning)", stroke: "var(--status-warning)" },
  Critical: { fill: "var(--surface-critical)", stroke: "var(--status-critical)" },
  Unknown: { fill: "var(--bg-panel)", stroke: "var(--text-secondary)" },
};
const PALETTE = [
  "var(--chart-blue)", "var(--chart-teal)", "var(--chart-amber)", "var(--accent-blue)",
  "var(--accent-teal)", "var(--chart-coral)",
];
const CHART_TOOLTIP_STYLE = {
  borderRadius: 10,
  border: "1px solid var(--border-subtle)",
  background: "var(--bg-card)",
  color: "var(--text-primary)",
};
const CHART_TICK = { fontSize: 11, fill: "var(--text-secondary)" };

/* ================================================================== */
/* Chhote helpers                                                      */
/* ================================================================== */
function CountUp({ value, format }) {
  const [v, setV] = useState(value ?? 0);
  const currentValue = useRef(value ?? 0);
  useEffect(() => {
    if (value === null || value === undefined) return undefined;
    let raf;
    const finish = () => {
      currentValue.current = value;
      setV(value);
    };
    if (document.visibilityState !== "visible") {
      finish();
      return undefined;
    }

    const startValue = currentValue.current;
    const t0 = performance.now();
    const tick = (t) => {
      const p = Math.min(1, (t - t0) / 900);
      const nextValue = startValue + (value - startValue) * (1 - Math.pow(1 - p, 3));
      currentValue.current = nextValue;
      setV(nextValue);
      if (p < 1) raf = requestAnimationFrame(tick);
    };
    const onVisibilityChange = () => {
      if (document.visibilityState !== "visible") {
        cancelAnimationFrame(raf);
        finish();
      }
    };
    document.addEventListener("visibilitychange", onVisibilityChange);
    raf = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(raf);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [value]);
  if (value === null || value === undefined) return "-";
  return (format || ((x) => Math.round(x).toLocaleString("en-IN")))(v);
}

export function Explain({ title = "What am I looking at?", children }) {
  return (
    <details className="explain" open>
      <summary>
        <span className="bulb"><Lightbulb size={17} /></span> {title}
      </summary>
      <div className="explain-body">{children}</div>
    </details>
  );
}

function Panel({ title, desc, right, children, className = "" }) {
  return (
    <div className={"panel " + className}>
      {(title || right) && (
        <div className="panel-head">
          <div>
            {title && <h2>{title}</h2>}
            {desc && <p className="desc">{desc}</p>}
          </div>
          {right && <div className="controls">{right}</div>}
        </div>
      )}
      {children}
    </div>
  );
}

/* ================================================================== */
/* Sidebar (left menu)                                                 */
/* ================================================================== */
export const NAV = [
  { key: "overview", icon: LayoutDashboard, label: "Overview" },
  { key: "monitoring", icon: Activity, label: "Monitoring" },
  { key: "graph", icon: Network, label: "Dependencies" },
  { key: "governance", icon: Scale, label: "API Governance" },
  { key: "ai", icon: Brain, label: "Anomalies and AI" },
];

export function Sidebar({ page, onNavigate, connected, dataText, collapsed, onToggle }) {
  return (
    <aside className={"sidebar" + (collapsed ? " collapsed" : "")}>
      <div className="sidebar-top">
        <div className="brand">
          <div className="brand-logo">
            {LOGO_IMAGE ? (
              <img src={LOGO_IMAGE} alt="logo" style={{ width: "100%", height: "100%", borderRadius: 14, objectFit: "cover" }} />
            ) : (
              <ShieldCheck size={24} color="var(--accent-blue)" />
            )}
          </div>
          <div className="brand-copy">
            <div className="brand-name">{APP_NAME}</div>
            <div className="brand-sub">{APP_TAGLINE}</div>
          </div>
        </div>
        <button
          className="sidebar-toggle"
          type="button"
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          aria-expanded={!collapsed}
          title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          onClick={onToggle}
        >
          {collapsed ? <ChevronRight size={18} /> : <ChevronLeft size={18} />}
        </button>
      </div>

      <nav className="nav">
        {NAV.map((n) => (
          <button
            key={n.key}
            className={"nav-item" + (page === n.key ? " active" : "")}
            onClick={() => onNavigate(n.key)}
            title={collapsed ? n.label : undefined}
            aria-label={n.label}
          >
            <span className="nav-icon"><n.icon size={19} /></span>
            <span className="nav-label">{n.label}</span>
          </button>
        ))}
      </nav>

      <div className="side-foot">
        <div className="status-line">
          <span className={"status-dot " + (connected ? "on" : "off")} />
          {connected ? "Backend connected" : "Backend offline"}
        </div>
        {dataText && <div className="side-note">{dataText}</div>}
        <div className="side-note">{MADE_BY}</div>
      </div>
    </aside>
  );
}

/* ================================================================== */
/* Overview page                                                       */
/* ================================================================== */
export function Pipeline({ steps }) {
  return (
    <div className="pipeline overview-pipeline">
      {steps.map((s, i) => (
        <div className="pipe-step overview-pipe-step" key={s.title} title={s.title}>
          <div className="pipe-icon" style={{ background: s.color }}><s.icon size={18} color="var(--bg-app)" /></div>
          <div>
            <div className="pipe-tag">{s.tag}</div>
            <div className="pipe-num">
              <CountUp value={s.value} /> <span>{s.unit}</span>
            </div>
          </div>
          {i < steps.length - 1 && <div className="pipe-arrow overview-pipe-arrow">›</div>}
        </div>
      ))}
    </div>
  );
}

export function StatCards({ summary, serviceCount }) {
  return (
    <div className="cards overview-kpis">
      <div className="card stat">
        <div className="label">Total requests</div>
        <div className="value"><CountUp value={summary ? summary.total_requests : null} /></div>
        <div className="hint">API calls logged</div>
        <Send className="stat-ico" size={46} />
      </div>
      <div className="card stat">
        <div className="label">Error rate</div>
        <div className="value">
          <CountUp value={summary ? summary.overall_error_rate * 100 : null} format={(x) => x.toFixed(2) + "%"} />
        </div>
        <div className="hint">status 500 and above</div>
        <AlertTriangle className="stat-ico" size={46} />
      </div>
      <div className="card stat">
        <div className="label">Services</div>
        <div className="value"><CountUp value={serviceCount} /></div>
        <div className="hint">registered</div>
        <Boxes className="stat-ico" size={46} />
      </div>
      <div className="card stat">
        <div className="label">Avg response</div>
        <div className="value">
          <CountUp
            value={summary ? summary.overall_avg_response_time_ms : null}
            format={(x) => `${Math.round(x)} ms`}
          />
        </div>
        <div className="hint">overall latency</div>
        <Gauge className="stat-ico" size={46} />
      </div>
    </div>
  );
}

export function OverviewStatusBanner({
  summary,
  cycleState,
  cycleError,
  services = [],
  graph = { nodes: [], edges: [] },
}) {
  const nameById = Object.fromEntries([
    ...(graph?.nodes || []).map((n) => [n.id, n.name]),
    ...(services || []).map((s) => [s.id, s.name]),
  ]);
  const results = summary?.endpoint_results || [];
  const failed = results.filter((row) => row.outcome !== "healthy");
  const checked = summary?.apis_checked ?? 0;
  const healthy = summary?.healthy_apis ?? 0;
  const hasChecks = checked > 0;
  const allHealthy = hasChecks && failed.length === 0 && (summary?.failed_apis ?? 0) === 0;

  const tone = failed.length > 0 ? "critical" : allHealthy ? "healthy" : "warning";

  return (
    <div className={`overview-status-banner ${tone}`} role="status">
      <div className="overview-banner-head">
        <div className="overview-banner-title">
          {failed.length > 0 ? (
            <AlertTriangle size={24} />
          ) : (
            <ShieldCheck size={24} />
          )}
          <div>
            <h2>
              {failed.length > 0
                ? `${failed.length} API ${failed.length === 1 ? "service" : "services"} failing`
                : allHealthy
                  ? `All APIs healthy (${healthy}/${checked})`
                  : `Monitoring status: ${monitoringCycleLabel(cycleState, summary)}`}
            </h2>
            <p className="overview-banner-sub">
              {hasChecks
                ? `Last checked ${fmtDateTime(summary?.last_cycle_timestamp)} · Avg ${Math.round(summary?.average_response_time_ms || 0)} ms`
                : (summary?.configuration_message || "Run a monitoring cycle to probe configured endpoints.")}
              {cycleState === "running" && " · Cycle running..."}
            </p>
          </div>
        </div>
        <span className={"badge " + (failed.length > 0 ? "Critical" : allHealthy ? "Healthy" : "Warning")}>
          {failed.length > 0 ? "FAIL" : allHealthy ? "PASS" : "PENDING"}
        </span>
      </div>

      {failed.length > 0 && (
        <div className="overview-banner-failures">
          {failed.map((row) => {
            const svcName = row.service_name || nameById[row.service_id] || `Service #${row.service_id}`;
            const statusText = monitoringStatusLabel(row.outcome, row.status_code);
            const callers = findUpstreamCallers(row.service_id, graph?.edges || [], nameById);
            return (
              <div className="overview-banner-failure-row" key={row.endpoint_id ?? `${row.service_id}-${row.endpoint}`}>
                <b>
                  {svcName} fail hai ({statusText}) · {row.method} {row.endpoint} · {Math.round(row.response_time_ms)} ms
                </b>
                <span>
                  {callers.length > 0
                    ? `Affected services: ${callers.join(", ")}`
                    : "Affected services: none observed in dependency graph"}
                  {row.error_detail ? ` · ${row.error_detail}` : ""}
                </span>
              </div>
            );
          })}
        </div>
      )}

      {cycleError && <div className="overview-banner-error">{cycleError}</div>}
    </div>
  );
}

export function OverviewApiKpis({ summary, anomalyCount }) {
  const totalApis = summary?.apis_checked ?? 0;
  const passedApis = summary?.healthy_apis ?? 0;
  const failedApis = summary?.failed_apis ?? 0;
  return (
    <div className="cards overview-api-kpis">
      <div className="card stat kpi-total">
        <div className="label">Total APIs</div>
        <div className="value"><CountUp value={totalApis} /></div>
        <div className="hint">monitored endpoints</div>
        <Activity className="stat-ico" size={46} />
      </div>
      <div className="card stat kpi-pass">
        <div className="label">Passed</div>
        <div className="value text-pass"><CountUp value={passedApis} /></div>
        <div className="hint">healthy checks</div>
        <ShieldCheck className="stat-ico" size={46} />
      </div>
      <div className="card stat kpi-fail">
        <div className="label">Failed</div>
        <div className="value text-fail"><CountUp value={failedApis} /></div>
        <div className="hint">outages or errors</div>
        <ServerCrash className="stat-ico" size={46} />
      </div>
      <div className="card stat kpi-anomalies">
        <div className="label">Anomalies</div>
        <div className="value"><CountUp value={anomalyCount} /></div>
        <div className="hint">detected by ML</div>
        <ScanSearch className="stat-ico" size={46} />
      </div>
    </div>
  );
}

export function ResponseTimeSummary({ summary }) {
  return (
    <div className="overview-response-time">
      <span>Average response time</span>
      <strong>
        <CountUp
          value={summary ? summary.overall_avg_response_time_ms : null}
          format={(x) => `${Math.round(x)} ms`}
        />
      </strong>
    </div>
  );
}

export function HealthDonut({ rows, compact = false }) {
  const data = useMemo(() => {
    const counts = { Healthy: 0, Warning: 0, Critical: 0 };
    rows.forEach((r) => {
      if (r.total_requests > 0 && counts[r.status] !== undefined) counts[r.status] += 1;
    });
    return Object.entries(counts).filter(([, v]) => v > 0).map(([name, value]) => ({ name, value }));
  }, [rows]);

  return (
    <Panel
      title="Service health"
      desc={compact ? undefined : "How many services are healthy right now"}
      className={compact ? "overview-health" : ""}
    >
      {data.length === 0 ? (
        <div className="empty">No traffic in this time range.</div>
      ) : (
        <>
          <div className="donut">
            <ResponsiveContainer width="100%" height={compact ? 136 : 220}>
              <PieChart>
                <Pie
                  data={data}
                  dataKey="value"
                  nameKey="name"
                  innerRadius={compact ? 36 : 64}
                  outerRadius={compact ? 52 : 92}
                  paddingAngle={3}
                  stroke="none"
                >
                  {data.map((d) => (
                    <Cell key={d.name} fill={STATUS_COLORS[d.name].stroke} />
                  ))}
                </Pie>
                <Tooltip contentStyle={CHART_TOOLTIP_STYLE} labelStyle={{ color: "var(--text-primary)" }} itemStyle={{ color: "var(--text-primary)" }} />
              </PieChart>
            </ResponsiveContainer>
            <div className="donut-center">
              <div className="donut-num">{rows.length}</div>
              <div className="donut-label">services</div>
            </div>
          </div>
          <div className="legend center">
            {["Healthy", "Warning", "Critical"].map((s) => (
              <span key={s}>
                <span className="dot" style={{ background: STATUS_COLORS[s].stroke }} />
                {s}: <b>{data.find((d) => d.name === s)?.value || 0}</b>
              </span>
            ))}
          </div>
        </>
      )}
    </Panel>
  );
}

export function AnomaliesByService({ counts }) {
  return (
    <Panel title="Anomalies by service" desc="Which service the ML model flagged most often">
      {counts.length === 0 ? (
        <div className="empty">No anomalies were detected in the selected time range.</div>
      ) : (
        <ResponsiveContainer width="100%" height={Math.max(160, counts.length * 44 + 20)}>
          <BarChart data={counts} layout="vertical" margin={{ top: 4, right: 36, left: 0, bottom: 0 }}>
            <XAxis type="number" hide />
            <YAxis type="category" dataKey="name" width={140} tick={{ fontSize: 12, fill: "var(--text-secondary)" }} axisLine={false} tickLine={false} />
            <Tooltip cursor={{ fill: "var(--bg-active)" }} contentStyle={CHART_TOOLTIP_STYLE} labelStyle={{ color: "var(--text-primary)" }} itemStyle={{ color: "var(--text-primary)" }} />
            <Bar dataKey="count" name="Anomalies" radius={[0, 8, 8, 0]} barSize={20}>
              {counts.map((c, i) => (
                <Cell key={c.name} fill={PALETTE[i % PALETTE.length]} />
              ))}
              <LabelList dataKey="count" position="right" style={{ fontSize: 12, fontWeight: 700, fill: "var(--text-primary)" }} />
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      )}
    </Panel>
  );
}

export function TopAnomalies({ items, recs, onOpen }) {
  return (
    <Panel title="Top anomalies" desc="The most unusual moments found by the ML model. Click one to see the AI advice.">
      {items.length === 0 ? (
        <div className="empty">No anomalies found yet.</div>
      ) : (
        <div className="toplist">
          {items.map((a, i) => (
            <button key={a.id} className="top-row" onClick={() => onOpen(a.id)}>
              <span className="rank">{i + 1}</span>
              <span className="top-main">
                <b>{a.service_name}</b>
                <small>{fmtDateTime(a.window_start)} · {Math.round(a.avg_response_ms)} ms · {pct(a.error_rate, 0)} errors</small>
              </span>
              <span className="score-pill">{Number(a.score).toFixed(2)}</span>
              {recs[a.id] && <span className={"badge " + recs[a.id].priority}>{recs[a.id].priority}</span>}
              <span className="chev">›</span>
            </button>
          ))}
        </div>
      )}
    </Panel>
  );
}

/* ================================================================== */
/* Monitoring page                                                     */
/* ================================================================== */
function monitoringCycleLabel(state, summary) {
  if (state === "running") return "Running";
  if (state === "incomplete") return "Incomplete or unconfirmed";
  if (state === "completed" && summary?.status === "no_endpoints") {
    return "Completed · no enabled endpoints";
  }
  if (state === "completed") return "Completed";
  return "Not run";
}

function monitoringStatusLabel(outcome, statusCode) {
  if (["timeout", "connection_error", "configuration_error", "worker_error"].includes(outcome)) {
    return `No HTTP response · monitor code ${statusCode}`;
  }
  return `HTTP ${statusCode}`;
}

function fmtDuration(seconds) {
  const s = Math.max(0, Math.round(Number(seconds) || 0));
  if (s < 60) return `${s}s`;
  const mins = Math.floor(s / 60);
  const rem = s % 60;
  if (mins < 60) return rem > 0 ? `${mins}m ${rem}s` : `${mins}m`;
  const hrs = Math.floor(mins / 60);
  const remMins = mins % 60;
  return remMins > 0 ? `${hrs}h ${remMins}m` : `${hrs}h`;
}

export function UptimePanel({ rows = [] }) {
  return (
    <Panel
      title="Service Uptime"
      desc="Uptime percentage calculated directly from persisted endpoint monitoring checks."
      className="monitoring-uptime"
    >
      {rows.length === 0 ? (
        <div className="empty">No monitoring checks recorded yet.</div>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Service</th>
                <th>Uptime %</th>
                <th>Healthy / Total</th>
                <th>Failed Checks</th>
                <th>Latest Status</th>
                <th>Last Checked</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((u) => {
                const badgeClass =
                  u.uptime_percent >= 99 ? "Healthy" : u.uptime_percent >= 90 ? "Warning" : "Critical";
                return (
                  <tr key={u.service_id}>
                    <td><b>{u.service_name}</b></td>
                    <td><span className={"badge " + badgeClass}>{Number(u.uptime_percent).toFixed(2)}%</span></td>
                    <td>{num(u.healthy_checks)} / {num(u.total_checks)}</td>
                    <td>{num(u.failed_checks)}</td>
                    <td>{monitoringStatusLabel(u.latest_outcome, u.latest_status_code)}</td>
                    <td>{fmtDateTime(u.last_checked_at)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

export function IncidentHistoryPanel({ incidents = [], limit = null, title = "Incident History" }) {
  const rows = limit ? incidents.slice(0, limit) : incidents;
  return (
    <Panel
      title={title}
      desc="Fail and recover intervals derived from live endpoint monitoring results."
      className="monitoring-incidents"
    >
      {rows.length === 0 ? (
        <div className="empty">No outage incidents recorded in monitoring history.</div>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Service</th>
                <th>Endpoint</th>
                <th>Status</th>
                <th>Fail Time</th>
                <th>Recover Time</th>
                <th>Duration</th>
                <th>HTTP Code</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((inc, idx) => (
                <tr key={`${inc.service_id}-${inc.fail_time}-${idx}`}>
                  <td><b>{inc.service_name}</b></td>
                  <td><span className="method">{inc.method}</span> <code>{inc.endpoint}</code></td>
                  <td>
                    <span className={"badge " + (inc.status === "ongoing" ? "Critical" : "Healthy")}>
                      {inc.status === "ongoing" ? "Ongoing" : "Recovered"}
                    </span>
                  </td>
                  <td>{fmtDateTime(inc.fail_time)}</td>
                  <td>{inc.recover_time ? fmtDateTime(inc.recover_time) : "Still failing"}</td>
                  <td>{fmtDuration(inc.duration_seconds)}</td>
                  <td>{monitoringStatusLabel(inc.outcome, inc.http_code)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

/* ================================================================== */
/* Shared Admin Token input & Demo Controls                           */
/* ================================================================== */
export function AdminTokenBar({ token, onTokenChange, hint, action = null }) {
  return (
    <div className="monitoring-token-row">
      <label className="monitoring-token">
        Admin token (MONITORING_ADMIN_TOKEN)
        <input
          type="password"
          autoComplete="off"
          value={token}
          onChange={(event) => onTokenChange(event.target.value)}
          placeholder="Enter MONITORING_ADMIN_TOKEN"
        />
        {hint && <span className="muted small">{hint}</span>}
      </label>
      {action}
    </div>
  );
}

export function DemoControls({ onTrigger, busy, statusMessage, errorMessage }) {
  return (
    <div className="demo-controls-compact">
      <div className="demo-controls-compact-row">
        <div className="demo-controls-compact-label">
          <b>Demo Controls</b>
          <span className="badge Warning">Demo only</span>
        </div>
        <div className="demo-controls-actions">
          <button
            type="button"
            className="small danger-btn"
            disabled={busy}
            onClick={() => onTrigger("fail")}
          >
            {busy === "fail" ? "Failing..." : "Fail Payment"}
          </button>
          <button
            type="button"
            className="small primary"
            disabled={busy}
            onClick={() => onTrigger("recover")}
          >
            {busy === "recover" ? "Recovering..." : "Recover Payment"}
          </button>
        </div>
      </div>
      {statusMessage && <div className="notice info small" style={{ marginTop: 10, marginBottom: 0 }}>{statusMessage}</div>}
      {errorMessage && <div className="notice error small" style={{ marginTop: 10, marginBottom: 0 }}>{errorMessage}</div>}
    </div>
  );
}

/* ================================================================== */
/* ML workflow panel (Train + Detect)                                 */
/* ================================================================== */
export function MlPanel({
  analysisStatus,
  token,
  onTokenChange,
  trainBusy,
  detectBusy,
  trainResult,
  detectResult,
  detectionHistory,
  historyLoading,
  mlError,
  onTrain,
  onDetect,
  onLoadHistory,
}) {
  const modelStatus = analysisStatus?.ml?.status;
  const anomalyRecords = analysisStatus?.ml?.anomaly_records ?? null;
  const lastTraining = analysisStatus?.ml?.last_training;
  const eligibleRecords = analysisStatus?.ml?.eligible_records;
  const lastDetection = analysisStatus?.ml?.last_detection;
  const lastDetectionAnomalies = analysisStatus?.ml?.last_detection_anomalies;
  const isTrained = modelStatus === "trained";
  const anyBusy = trainBusy || detectBusy;

  return (
    <div className="panel ml-panel">
      <div className="panel-head">
        <div>
          <h2>ML Anomaly Detection</h2>
          <p className="desc">
            Train the Isolation Forest model on your traffic logs, then run detection to find unusual windows.
            Training and detection are explicit actions — they never run automatically.
          </p>
        </div>
      </div>

      <div className="ml-status-row">
        <div className="ml-status-item">
          <span className="ml-status-label">Model status</span>
          <span className={"badge " + (isTrained ? "Active" : "Unused")}>
            {modelStatus === "trained" ? "Trained" : modelStatus === "not_trained" ? "Not trained" : "Checking…"}
          </span>
        </div>
        {isTrained && lastTraining && (
          <div className="ml-status-item">
            <span className="ml-status-label">Last training</span>
            <span className="ml-status-detail">{fmtDateTime(lastTraining)}</span>
          </div>
        )}
        {isTrained && eligibleRecords !== null && (
          <div className="ml-status-item">
            <span className="ml-status-label">Eligible training records</span>
            <b className="ml-status-value">{eligibleRecords.toLocaleString()}</b>
            <span className="ml-status-hint">(runtime + ingested)</span>
          </div>
        )}
        <div className="ml-status-item">
          <span className="ml-status-label">Stored anomaly records</span>
          <b className="ml-status-value">{anomalyRecords !== null ? anomalyRecords : "—"}</b>
        </div>
        {lastDetection && (
          <div className="ml-status-item">
            <span className="ml-status-label">Last successful detection</span>
            <span className="ml-status-detail">
              {fmtDateTime(lastDetection)}
              {lastDetectionAnomalies !== null && ` · ${lastDetectionAnomalies} anomalies`}
            </span>
          </div>
        )}
        {trainResult && (
          <div className="ml-status-item">
            <span className="ml-status-label">Recent training result</span>
            <span className="ml-status-detail">
              {trainResult.windows_used} windows · contamination {trainResult.contamination}
            </span>
          </div>
        )}
        {detectResult && (
          <div className="ml-status-item">
            <span className="ml-status-label">Recent detection result</span>
            <span className="ml-status-detail">
              {detectResult.anomalies_detected} anomalies detected · {detectResult.anomalies_updated} records updated
            </span>
          </div>
        )}
      </div>

      {mlError && (
        <div className="notice error ml-error">
          {mlError.includes("Too few feature windows") || mlError.includes("Need at least") ? (
            <>
              <b>Not enough data to train:</b> {mlError}
              {" "}
              <span className="muted small">
                (Only runtime + ingested logs are eligible; monitoring probes and simulated logs are excluded.)
              </span>
            </>
          ) : mlError.includes("not been trained") || mlError.includes("train first") ? (
            <>
              <b>Model not trained yet.</b> Run <em>Train Model</em> first, then try detection again.
            </>
          ) : mlError.includes("Insufficient data") || mlError.includes("insufficient_data") ? (
            <>
              <b>Not enough data for detection.</b> {mlError}
            </>
          ) : (
            mlError
          )}
        </div>
      )}

      <AdminTokenBar
        token={token}
        onTokenChange={onTokenChange}
        hint="Required for Train Model and Detect Anomalies (stored in this browser session only)."
      />

      <div className="ml-actions">
        <div className="ml-action-block">
          <button
            className="primary"
            disabled={anyBusy}
            onClick={onTrain}
            title="Build 5-minute feature windows from runtime and ingested logs, then train the Isolation Forest model"
          >
            {trainBusy ? (
              <><RefreshCwIcon size={15} className="spin" /> Training…</>
            ) : (
              <>Train Model</>
            )}
          </button>
          <p className="ml-action-hint">
            Trains a new Isolation Forest model on all runtime and ingested API logs (monitoring
            probe traffic is excluded). Replaces any previously trained model.
          </p>
        </div>
        <div className="ml-action-block">
          <button
            className={isTrained ? "primary" : ""}
            disabled={anyBusy || !isTrained}
            onClick={onDetect}
            title={isTrained ? "Score every five-minute window and save anomalies to the database" : "Train the model first"}
          >
            {detectBusy ? (
              <><RefreshCwIcon size={15} className="spin" /> Detecting…</>
            ) : (
              <>Detect Anomalies</>
            )}
          </button>
          <p className="ml-action-hint">
            {isTrained
              ? "Scores every five-minute window with the trained model and saves detected anomalies."
              : "Train the model first to enable anomaly detection."}
          </p>
        </div>
      </div>

      {onLoadHistory && (
        <div className="ml-history-section">
          <button
            className="small"
            onClick={onLoadHistory}
            disabled={anyBusy}
            title="Load recent detection run history"
          >
            {historyLoading ? "Loading history..." : "View Detection History"}
          </button>
        </div>
      )}

      {historyLoading && <div className="empty">Loading detection history...</div>}
      {detectionHistory && detectionHistory.length === 0 && !historyLoading && (
        <div className="empty">No detection runs have been recorded yet.</div>
      )}
      {detectionHistory && detectionHistory.length > 0 && (
        <div className="ml-history-table">
          <h3>Detection History</h3>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Started</th>
                  <th>Completed</th>
                  <th>Status</th>
                  <th>Windows Analyzed</th>
                  <th>Anomalies Found</th>
                  <th>Artifact Version</th>
                </tr>
              </thead>
              <tbody>
                {detectionHistory.map((run) => (
                  <tr key={run.id}>
                    <td>{fmtDateTime(run.started_at)}</td>
                    <td>{fmtDateTime(run.completed_at)}</td>
                    <td>
                      <span className={"badge " + (
                        run.status === "completed" ? "Active" :
                        run.status === "failed" ? "Critical" :
                        run.status === "insufficient_data" ? "Warning" : "Unused"
                      )}>
                        {run.status}
                      </span>
                    </td>
                    <td>{run.windows_analyzed !== null ? run.windows_analyzed : "—"}</td>
                    <td>{run.anomalies_found !== null ? run.anomalies_found : "—"}</td>
                    <td className="wrap"><small>{run.artifact_version || "—"}</small></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

// Inline icon helper so we don't need an extra import at the top of this component
function RefreshCwIcon({ size, className }) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      style={{ verticalAlign: "-3px", marginRight: 6 }}
    >
      <polyline points="23 4 23 10 17 10" />
      <polyline points="1 20 1 14 7 14" />
      <path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15" />
    </svg>
  );
}

export function MonitoringPanel({
  services,
  summary,
  cycleState,
  cycleError,
  endpoints,
  token,
  onTokenChange,
  onRegisterService,
  onSaveEndpoint,
  onLoadHistory,
  history,
  busy,
  error,
  onRunMonitoring,
  monitoringRunning,
}) {
  const [serviceId, setServiceId] = useState("");
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [method, setMethod] = useState("GET");
  const [timeoutSeconds, setTimeoutSeconds] = useState("5");
  const [tokenEnvVar, setTokenEnvVar] = useState("");
  const [serviceName, setServiceName] = useState("");
  const [serviceOwner, setServiceOwner] = useState("");
  const [serviceDescription, setServiceDescription] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [registrationEndpoints, setRegistrationEndpoints] = useState([
    { name: "health", health_check_path: "/health", method: "GET", timeout_seconds: "5", token_env_var: "" },
  ]);
  const [registrationSuccess, setRegistrationSuccess] = useState("");

  async function submit(event) {
    event.preventDefault();
    setRegistrationSuccess("");
    const saved = await onSaveEndpoint({
      service_id: Number(serviceId),
      name,
      url,
      method,
      timeout_seconds: Number(timeoutSeconds),
      token_env_var: tokenEnvVar || null,
      enabled: true,
    });
    if (saved) {
      setName("");
      setUrl("");
      setTokenEnvVar("");
    }
  }

  async function submitRegistration(event) {
    event.preventDefault();
    setRegistrationSuccess("");
    const registered = await onRegisterService({
      name: serviceName,
      owner: serviceOwner || null,
      description: serviceDescription || null,
      base_url: baseUrl,
      endpoints: registrationEndpoints.map((endpoint) => ({
        ...endpoint,
        timeout_seconds: Number(endpoint.timeout_seconds),
        token_env_var: endpoint.token_env_var || null,
      })),
    });
    if (registered) {
      setRegistrationSuccess(
        `Registered ${serviceName} with ${registrationEndpoints.length} monitored endpoint${registrationEndpoints.length === 1 ? "" : "s"}.`
      );
      setServiceName("");
      setServiceOwner("");
      setServiceDescription("");
      setBaseUrl("");
      setRegistrationEndpoints([
        { name: "health", health_check_path: "/health", method: "GET", timeout_seconds: "5", token_env_var: "" },
      ]);
    }
  }

  function updateRegistrationEndpoint(index, field, value) {
    setRegistrationEndpoints((current) => current.map((endpoint, itemIndex) => (
      itemIndex === index ? { ...endpoint, [field]: value } : endpoint
    )));
  }

  return (
    <>
      <Panel
        title="Real endpoint monitoring"
        desc="Register a service with explicit GET/HEAD health checks. Monitoring events are separate from customer traffic."
        className="monitoring-setup"
      >
        <div className={`notice ${cycleState === "incomplete" ? "error" : "info"}`}>
          <strong>Monitoring cycle: {monitoringCycleLabel(cycleState, summary)}</strong>
          {cycleState === "running" && (
            <div>The cycle is running. Previously saved results remain visible until it completes.</div>
          )}
          {cycleError && <div>{cycleError}</div>}
        </div>
        {summary?.configuration_message && (
          <div className="notice info">{summary.configuration_message}</div>
        )}
        <div className="monitoring-token-row">
          <label className="monitoring-token">
            Monitoring admin token
            <input
              type="password"
              autoComplete="off"
              value={token}
              onChange={(event) => onTokenChange(event.target.value)}
              placeholder="Enter MONITORING_ADMIN_TOKEN"
            />
          </label>
          <button
            className="primary"
            type="button"
            disabled={!token || monitoringRunning}
            title={token ? "Run a live probe cycle against all configured endpoints" : "Enter the monitoring admin token first"}
            onClick={onRunMonitoring}
          >
            {monitoringRunning ? "Monitoring…" : "Run monitoring checks"}
          </button>
        </div>
        {error && <div className="notice error">{error}</div>}
        {registrationSuccess && <div className="notice success">{registrationSuccess}</div>}
        <form className="monitoring-config-form" onSubmit={submitRegistration}>
          <label>
            Service name
            <input required maxLength={120} value={serviceName} onChange={(event) => setServiceName(event.target.value)} />
          </label>
          <label>
            Owner
            <input value={serviceOwner} onChange={(event) => setServiceOwner(event.target.value)} />
          </label>
          <label>
            Description
            <input value={serviceDescription} onChange={(event) => setServiceDescription(event.target.value)} />
          </label>
          <label>
            Base URL
            <input required type="url" value={baseUrl} onChange={(event) => setBaseUrl(event.target.value)} placeholder="https://service.example/api" />
          </label>
          {registrationEndpoints.map((endpoint, index) => (
            <fieldset className="monitoring-endpoint-registration" key={index}>
              <legend>Health check {index + 1}</legend>
              <label>
                Endpoint name
                <input required maxLength={120} value={endpoint.name} onChange={(event) => updateRegistrationEndpoint(index, "name", event.target.value)} />
              </label>
              <label>
                Health-check path
                <input required value={endpoint.health_check_path} onChange={(event) => updateRegistrationEndpoint(index, "health_check_path", event.target.value)} placeholder="/health" />
              </label>
              <label>
                Method
                <select value={endpoint.method} onChange={(event) => updateRegistrationEndpoint(index, "method", event.target.value)}>
                  <option value="GET">GET</option>
                  <option value="HEAD">HEAD</option>
                </select>
              </label>
              <label>
                Timeout (seconds)
                <input required type="number" min="0.1" max="30" step="0.1" value={endpoint.timeout_seconds} onChange={(event) => updateRegistrationEndpoint(index, "timeout_seconds", event.target.value)} />
              </label>
              <label>
                Optional bearer token environment variable
                <input value={endpoint.token_env_var} onChange={(event) => updateRegistrationEndpoint(index, "token_env_var", event.target.value)} placeholder="MONITORING_TARGET_TOKEN_SERVICE" />
              </label>
              {registrationEndpoints.length > 1 && (
                <button className="small" type="button" onClick={() => setRegistrationEndpoints((current) => current.filter((_, itemIndex) => itemIndex !== index))}>
                  Remove endpoint
                </button>
              )}
            </fieldset>
          ))}
          <div className="monitoring-registration-actions">
            <button
              className="small"
              type="button"
              onClick={() => setRegistrationEndpoints((current) => [
                ...current,
                { name: "", health_check_path: "/health", method: "GET", timeout_seconds: "5", token_env_var: "" },
              ])}
            >
              Add health check
            </button>
            <button className="primary" type="submit" disabled={busy || !token}>
              {busy ? "Registering..." : "Register service"}
            </button>
          </div>
        </form>
        <form className="monitoring-config-form" onSubmit={submit}>
          <h3>Add a health check to an existing service</h3>
          <label>
            Registered service
            <select required value={serviceId} onChange={(event) => setServiceId(event.target.value)}>
              <option value="">Select a service</option>
              {services.map((service) => (
                <option key={service.id} value={service.id}>{service.name}</option>
              ))}
            </select>
          </label>
          <label>
            Endpoint name
            <input required maxLength={120} value={name} onChange={(event) => setName(event.target.value)} />
          </label>
          <label>
            Absolute HTTP(S) URL
            <input required type="url" value={url} onChange={(event) => setUrl(event.target.value)} placeholder="https://service.example/health" />
          </label>
          <label>
            Method
            <select value={method} onChange={(event) => setMethod(event.target.value)}>
              <option value="GET">GET</option>
              <option value="HEAD">HEAD</option>
            </select>
          </label>
          <label>
            Timeout (seconds)
            <input required type="number" min="0.1" max="30" step="0.1" value={timeoutSeconds} onChange={(event) => setTimeoutSeconds(event.target.value)} />
          </label>
          <label>
            Optional bearer token environment variable
            <input value={tokenEnvVar} onChange={(event) => setTokenEnvVar(event.target.value)} placeholder="MONITORING_TARGET_TOKEN_SERVICE" />
          </label>
          <button className="primary" type="submit" disabled={busy || !token || !services.length}>
            {busy ? "Saving..." : "Add monitored endpoint"}
          </button>
        </form>
        <div className="monitoring-cycle-stats">
          <div><span>APIs checked</span><b>{num(summary?.apis_checked)}</b></div>
          <div><span>Healthy</span><b>{num(summary?.healthy_apis)}</b></div>
          <div><span>Failed</span><b>{num(summary?.failed_apis)}</b></div>
          <div><span>Timeouts</span><b>{num(summary?.timeout_apis)}</b></div>
          <div><span>HTTP 4xx</span><b>{num(summary?.http_4xx_errors)}</b></div>
          <div><span>HTTP 5xx</span><b>{num(summary?.http_5xx_errors)}</b></div>
          <div><span>Average response</span><b>{Math.round(summary?.average_response_time_ms || 0)} ms</b></div>
          <div><span>Last cycle</span><b>{fmtDateTime(summary?.last_cycle_timestamp)}</b></div>
        </div>
      </Panel>

      <Panel title="Configured endpoints" desc="Endpoint checks run once per Refresh cycle. No configured endpoint means no live probe is sent.">
        {!token ? (
          <div className="empty">Enter the monitoring admin token to view and manage endpoint configuration.</div>
        ) : endpoints.length === 0 ? (
          <div className="empty">No endpoints are configured. Add a registered service endpoint above.</div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>Service</th><th>Name</th><th>Method / URL</th><th>Timeout</th><th>Enabled</th><th>Latest result</th><th>History</th></tr>
              </thead>
              <tbody>
                {endpoints.map((endpoint) => {
                  const result = summary?.endpoint_results?.find((row) => row.endpoint_id === endpoint.id);
                  return (
                    <tr key={endpoint.id}>
                      <td>{endpoint.service_name}</td>
                      <td>{endpoint.name}</td>
                      <td><span className="method">{endpoint.method}</span> <code>{endpoint.url}</code></td>
                      <td>{endpoint.timeout_seconds}s</td>
                      <td>{endpoint.enabled ? "Yes" : "No"}</td>
                      <td className="wrap">
                        {result ? (
                          <>
                            <div><strong>{result.outcome}</strong> · {monitoringStatusLabel(result.outcome, result.status_code)}</div>
                            <div>{Math.round(result.response_time_ms)} ms · {fmtDateTime(result.timestamp)}</div>
                          </>
                        ) : "Not checked in latest cycle"}
                        {result?.error_detail && <div className="muted small">{result.error_detail}</div>}
                      </td>
                      <td><button className="small" type="button" disabled={busy} onClick={() => onLoadHistory(endpoint.id)}>View</button></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      {history && (
        <Panel title="Endpoint history" desc={`Recent persisted monitoring events for endpoint ${history.endpointId}.`}>
          {history.rows.length === 0 ? (
            <div className="empty">No monitoring results have been stored for this endpoint.</div>
          ) : (
            <div className="table-wrap">
              <table>
                <thead><tr><th>Timestamp</th><th>Method / endpoint</th><th>Status</th><th>Response</th><th>Result</th><th>Details</th></tr></thead>
                <tbody>
                  {history.rows.map((row) => {
                    const metadata = JSON.parse(row.request_metadata || "{}");
                    return (
                      <tr key={row.id}>
                        <td>{fmtDateTime(row.timestamp)}</td>
                        <td><span className="method">{row.method}</span> <code>{row.endpoint}</code></td>
                        <td>{monitoringStatusLabel(metadata.outcome, row.status_code)}</td>
                        <td>{Math.round(row.response_time_ms)} ms</td>
                        <td>{metadata.outcome || row.source}</td>
                        <td className="wrap">{metadata.error_detail || "—"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      )}
    </>
  );
}

function findUpstreamCallers(serviceId, edges = [], nameById = {}) {
  if (!serviceId || !Array.isArray(edges) || edges.length === 0) return [];
  const visited = new Set([serviceId]);
  const queue = [serviceId];
  const callers = [];
  while (queue.length > 0) {
    const targetId = queue.shift();
    for (const edge of edges) {
      if (edge.target === targetId && edge.source != null && !visited.has(edge.source)) {
        visited.add(edge.source);
        queue.push(edge.source);
        callers.push(edge.source_name || nameById[edge.source] || `Service #${edge.source}`);
      }
    }
  }
  return callers;
}

export function getFailureAlertKey(summary) {
  const failed = (summary?.endpoint_results || []).filter((row) => row.outcome !== "healthy");
  if (failed.length === 0) return "";
  return failed
    .map((row) => `${row.service_id}:${row.endpoint_id}:${row.outcome}:${row.status_code}`)
    .sort()
    .join("|");
}

export function FailureAlertPopup({
  summary,
  services = [],
  graph = { nodes: [], edges: [] },
  dismissedKey,
  onDismiss,
  onOpenMonitoring,
}) {
  const failed = (summary?.endpoint_results || []).filter((row) => row.outcome !== "healthy");
  const failureKey = getFailureAlertKey(summary);
  if (failed.length === 0 || failureKey === dismissedKey) {
    return null;
  }

  const nameById = Object.fromEntries([
    ...(graph?.nodes || []).map((n) => [n.id, n.name]),
    ...(services || []).map((s) => [s.id, s.name]),
  ]);

  return (
    <div className="failure-alert-popup" role="alertdialog" aria-live="assertive" aria-label="Service failure alert">
      <div className="failure-alert-head">
        <div className="failure-alert-title">
          <AlertTriangle size={18} />
          <span>Service Failure Alert ({failed.length})</span>
        </div>
        <button
          type="button"
          className="failure-alert-close"
          aria-label="Dismiss failure alert"
          onClick={() => onDismiss(failureKey)}
        >
          <X size={16} />
        </button>
      </div>
      <div className="failure-alert-body">
        {failed.map((row) => {
          const svcName = row.service_name || nameById[row.service_id] || `Service #${row.service_id}`;
          const statusText = monitoringStatusLabel(row.outcome, row.status_code);
          const callers = findUpstreamCallers(row.service_id, graph?.edges || [], nameById);
          return (
            <div className="failure-alert-item" key={row.endpoint_id ?? `${row.service_id}-${row.endpoint}`}>
              <div>
                <b>{svcName}</b> ({statusText}) · <code>{row.method} {row.endpoint}</code>
              </div>
              <div className="muted small">
                {callers.length > 0
                  ? `Affected callers: ${callers.join(", ")}`
                  : "No upstream caller dependency observed"}
                {" · "}
                {fmtDateTime(row.timestamp)}
              </div>
            </div>
          );
        })}
      </div>
      <div className="failure-alert-actions">
        <button type="button" className="small primary" onClick={onOpenMonitoring}>
          Open Monitoring
        </button>
        <button type="button" className="small" onClick={() => onDismiss(failureKey)}>
          Dismiss
        </button>
      </div>
    </div>
  );
}

export function MonitoringOverview({
  summary,
  services = [],
  graph = { nodes: [], edges: [] },
  uptime = [],
}) {
  const nameById = Object.fromEntries([
    ...(graph?.nodes || []).map((n) => [n.id, n.name]),
    ...(services || []).map((s) => [s.id, s.name]),
  ]);
  const uptimeById = Object.fromEntries((uptime || []).map((u) => [u.service_id, u]));
  const results = summary?.endpoint_results || [];
  return (
    <Panel
      title="Monitored API status"
      desc={
        summary?.last_cycle_timestamp
          ? `Last checked: ${fmtDateTime(summary.last_cycle_timestamp)} · ${num(summary?.apis_checked)} endpoints`
          : "Live PASS/FAIL status of each configured endpoint."
      }
      className="monitoring-overview"
    >
      {results.length === 0 ? (
        <div className="empty">No endpoint monitoring results yet.</div>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Service</th>
                <th>Endpoint</th>
                <th>Result</th>
                <th>Status</th>
                <th>Uptime</th>
                <th>Time</th>
              </tr>
            </thead>
            <tbody>
              {results.map((row) => {
                const svcName = row.service_name || nameById[row.service_id] || `Service #${row.service_id}`;
                const passed = row.outcome === "healthy";
                const svcUptime = uptimeById[row.service_id];
                return (
                  <tr key={row.endpoint_id ?? `${row.service_id}-${row.endpoint}`}>
                    <td><b>{svcName}</b></td>
                    <td><span className="method">{row.method}</span> <code>{row.endpoint}</code></td>
                    <td>
                      <span className={"badge " + (passed ? "Healthy" : "Critical")}>
                        {passed ? "PASS" : "FAIL"}
                      </span>
                    </td>
                    <td>{monitoringStatusLabel(row.outcome, row.status_code)}</td>
                    <td>{svcUptime ? `${Number(svcUptime.uptime_percent).toFixed(2)}%` : "—"}</td>
                    <td>{Math.round(row.response_time_ms)} ms · {fmtDateTime(row.timestamp)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

export function HealthTable({ rows, selectedId, onSelect, rangeLabel }) {
  const noTraffic = rows.length > 0 && rows.every((r) => r.total_requests === 0);
  return (
    <Panel
      title="Service health"
      desc={`Time range: ${rangeLabel}. Select a service to update both charts.`}
      className="monitoring-health"
    >
      {noTraffic && <div className="notice info">No traffic in this time range. Choose "All data" at the top.</div>}
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Service</th>
              <th>Status</th>
              <th>Requests</th>
              <th>Error rate</th>
              <th>p95 response</th>
              <th>Reason</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr
                key={r.service_id}
                className={"clickable" + (r.service_id === selectedId ? " selected" : "")}
                onClick={() => onSelect(r.service_id)}
              >
                <td><b>{r.service_name}</b></td>
                <td><span className={"badge " + r.status}>{r.status}</span></td>
                <td>{num(r.total_requests)}</td>
                <td>{pct(r.error_rate, 2)}</td>
                <td>{Math.round(r.p95_response_time_ms)} ms</td>
                <td className="wrap">{r.reason}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

export function TrendCharts({ series, anomalies, services, selectedId, onSelect, loading }) {
  const data = useMemo(() => {
    const rows = (series || []).map((b) => {
      const has = b.total_requests > 0;
      const d = parseUtc(b.bucket_start);
      return {
        ts: d ? d.getTime() : 0,
        ms: has ? b.avg_response_time_ms : null,
        err: has ? Number((b.error_rate * 100).toFixed(2)) : null,
      };
    });
    const first = rows.findIndex((r) => r.ms !== null);
    let last = -1;
    rows.forEach((r, i) => {
      if (r.ms !== null) last = i;
    });
    return first === -1 ? [] : rows.slice(first, last + 1);
  }, [series]);

  const marks = useMemo(() => {
    if (data.length === 0) return [];
    const lo = data[0].ts;
    const hi = data[data.length - 1].ts;
    return (anomalies || [])
      .map((a) => parseUtc(a.window_start)?.getTime())
      .filter((t) => t && t >= lo && t <= hi);
  }, [anomalies, data]);

  const axis = (
    <XAxis
      dataKey="ts"
      type="number"
      scale="time"
      domain={["dataMin", "dataMax"]}
      tickFormatter={fmtAxis}
      tick={CHART_TICK}
      minTickGap={60}
      axisLine={false}
      tickLine={false}
    />
  );
  const tip = <Tooltip labelFormatter={(v) => fmtAxis(v)} contentStyle={CHART_TOOLTIP_STYLE} labelStyle={{ color: "var(--text-primary)" }} itemStyle={{ color: "var(--text-primary)" }} />;
  const hasData = data.length > 0;

  return (
    <Panel
      title="Response time and errors over time"
      className="monitoring-trends-panel"
      desc="Red markers show ML-detected anomalies."
      right={
        <select
          aria-label="Select service for charts"
          value={selectedId ?? ""}
          onChange={(e) => onSelect(Number(e.target.value))}
        >
          {services.map((s) => (
            <option key={s.service_id} value={s.service_id}>{s.service_name}</option>
          ))}
        </select>
      }
    >
      {loading && <div className="empty">Loading charts...</div>}
      {!loading && !hasData && <div className="empty">This service has no data in the selected time range.</div>}
      {!loading && hasData && (
        <div className="charts monitoring-charts">
          <div className="chart-box">
            <div className="chart-title">Average response time (ms)</div>
            <ResponsiveContainer width="100%" height={220}>
              <AreaChart data={data} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                <defs>
                  <linearGradient id="gMs" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="var(--chart-blue)" stopOpacity={0.24} />
                    <stop offset="95%" stopColor="var(--chart-blue)" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--border-subtle)" vertical={false} />
                {axis}
                <YAxis tick={CHART_TICK} domain={[0, "auto"]} width={42} axisLine={false} tickLine={false} />
                {tip}
                {marks.map((t, i) => (
                  <ReferenceLine key={i} x={t} stroke="var(--status-critical)" strokeOpacity={0.65} strokeWidth={2} />
                ))}
                <Area type="monotone" dataKey="ms" name="Avg ms" stroke="var(--chart-blue)" strokeWidth={2.5} fill="url(#gMs)" connectNulls={false} />
              </AreaChart>
            </ResponsiveContainer>
          </div>
          <div className="chart-box">
            <div className="chart-title">Error rate (%)</div>
            <ResponsiveContainer width="100%" height={220}>
              <AreaChart data={data} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
                <defs>
                  <linearGradient id="gErr" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="var(--chart-coral)" stopOpacity={0.22} />
                    <stop offset="95%" stopColor="var(--chart-coral)" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--border-subtle)" vertical={false} />
                {axis}
                <YAxis tick={CHART_TICK} domain={[0, "auto"]} width={42} axisLine={false} tickLine={false} />
                {tip}
                {marks.map((t, i) => (
                  <ReferenceLine key={i} x={t} stroke="var(--status-critical)" strokeOpacity={0.65} strokeWidth={2} />
                ))}
                <Area type="monotone" dataKey="err" name="Error %" stroke="var(--chart-coral)" strokeWidth={2.5} fill="url(#gErr)" connectNulls={false} />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}
      <div className="legend">
        <span><span className="dot" style={{ background: "var(--chart-blue)" }} />Average response time</span>
        <span><span className="dot" style={{ background: "var(--chart-coral)" }} />Error rate</span>
        <span><span className="vline" />ML anomaly ({marks.length})</span>
      </div>
    </Panel>
  );
}

export function EndpointTable({ rows, serviceName }) {
  const [showAll, setShowAll] = useState(false);
  useEffect(() => setShowAll(false), [rows]);

  return (
    <Panel
      title="Slowest endpoints"
      desc={`Slow or failing endpoints for ${serviceName || "this service"}.`}
      className="monitoring-endpoints"
      right={rows.length > 5 && (
        <button className="small" type="button" onClick={() => setShowAll((expanded) => !expanded)}>
          {showAll ? "Show less" : "Show more"}
        </button>
      )}
    >
      {rows.length === 0 ? (
        <div className="empty">No endpoint data in this time range.</div>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Endpoint</th>
                <th>Method</th>
                <th>Requests</th>
                <th>Avg</th>
                <th>p95</th>
                <th>Error rate</th>
              </tr>
            </thead>
            <tbody>
              {rows.slice(0, showAll ? rows.length : 5).map((r) => (
                <tr key={r.method + r.endpoint}>
                  <td><code>{r.endpoint}</code></td>
                  <td><span className="method">{r.method}</span></td>
                  <td>{num(r.total_requests)}</td>
                  <td>{Math.round(r.avg_response_time_ms)} ms</td>
                  <td>{Math.round(r.p95_response_time_ms)} ms</td>
                  <td>{pct(r.error_rate, 2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

/* ================================================================== */
/* Dependency graph page                                               */
/* ================================================================== */
const NODE_W = 200;
const NODE_H = 60;
const COL_GAP = 150;
const ROW_GAP = 32;
const PAD = 28;

function computeLayout(nodes, edges) {
  const level = {};
  nodes.forEach((n) => (level[n.id] = 0));
  const cap = Math.max(nodes.length - 1, 0);
  for (let i = 0; i < nodes.length; i++) {
    let changed = false;
    for (const e of edges) {
      if (level[e.source] === undefined || level[e.target] === undefined) continue;
      if (level[e.target] < level[e.source] + 1 && level[e.source] + 1 <= cap) {
        level[e.target] = level[e.source] + 1;
        changed = true;
      }
    }
    if (!changed) break;
  }
  const columns = {};
  nodes.forEach((n) => (columns[level[n.id]] = [...(columns[level[n.id]] || []), n]));
  const colKeys = Object.keys(columns).map(Number).sort((a, b) => a - b);
  const maxRows = Math.max(1, ...colKeys.map((k) => columns[k].length));
  const pos = {};
  colKeys.forEach((k, ci) => {
    const list = columns[k];
    const offset = (maxRows - list.length) / 2;
    list.forEach((n, ri) => {
      pos[n.id] = { x: PAD + ci * (NODE_W + COL_GAP), y: PAD + (ri + offset) * (NODE_H + ROW_GAP) };
    });
  });
  return {
    pos,
    width: PAD * 2 + colKeys.length * NODE_W + Math.max(colKeys.length - 1, 0) * COL_GAP,
    height: PAD * 2 + maxRows * NODE_H + (maxRows - 1) * ROW_GAP,
  };
}

function dependencyEdgeKey(edge) {
  return `${edge.source}:${edge.target}`;
}

function analyze(nodes, edges) {
  const out = {};
  const inn = {};
  nodes.forEach((n) => {
    out[n.id] = [];
    inn[n.id] = [];
  });
  edges.forEach((e) => {
    if (out[e.source] && inn[e.target]) {
      out[e.source].push(e.target);
      inn[e.target].push(e.source);
    }
  });
  // Agar "id" fail ho jaye to kaun kaun (seedha ya ghuma ke) affect hoga = usko call karne wale sab
  const affected = (id) => {
    const seen = new Set();
    const stack = [...(inn[id] || [])];
    while (stack.length) {
      const x = stack.pop();
      if (seen.has(x)) continue;
      seen.add(x);
      stack.push(...(inn[x] || []));
    }
    seen.delete(id);
    return [...seen];
  };
  return { out, inn, affected };
}

export function DependencyGraph({
  nodes,
  edges,
  documentedEdges = [],
  healthById,
  anomalyCountById,
  selected,
  onSelect,
}) {
  const observedEdgeKeys = new Set(edges.map(dependencyEdgeKey));
  const documentedOnlyEdges = documentedEdges.filter(
    (edge) => !observedEdgeKeys.has(dependencyEdgeKey(edge))
  );
  const layout = useMemo(() => {
    const observedKeys = new Set(edges.map(dependencyEdgeKey));
    const documentedOnly = documentedEdges.filter(
      (edge) => !observedKeys.has(dependencyEdgeKey(edge))
    );
    return computeLayout(nodes, [...edges, ...documentedOnly]);
  }, [nodes, edges, documentedEdges]);
  const graph = useMemo(() => analyze(nodes, edges), [nodes, edges]);
  const nameOf = (id) => nodes.find((n) => n.id === id)?.name || String(id);
  const maxCalls = Math.max(1, ...edges.map((e) => e.call_count));

  const blast = selected ? graph.affected(selected) : [];
  const related = new Set(selected ? [selected, ...graph.out[selected], ...graph.inn[selected]] : []);

  const ranking = useMemo(
    () =>
      nodes
        .map((n) => ({ id: n.id, name: n.name, count: graph.affected(n.id).length }))
        .sort((a, b) => b.count - a.count),
    [nodes, graph]
  );

  const sel = selected ? nodes.find((n) => n.id === selected) : null;
  const h = sel ? healthById[sel.id] : null;

  return (
    <div className="dependencies-layout">
      <div className="dependencies-main">
      <Panel title="Service dependency map" className="dependency-map-panel">
        {nodes.length === 0 ? (
          <div className="empty dependency-empty-state">
            <div className="empty-icon-wrap"><Network size={44} /></div>
            <div className="empty-title">No service relationships mapped yet</div>
            <div className="empty-desc">
              Service dependencies are discovered automatically from trace-backed API traffic or documented architecture definitions.
            </div>
          </div>
        ) : (
          <div className="graph-wrap">
            <svg
              width="100%"
              style={{ maxWidth: layout.width, display: "block", margin: "0 auto" }}
              viewBox={`0 0 ${layout.width} ${layout.height}`}
              onClick={() => onSelect(null)}
            >
              <defs>
                <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse" markerWidth="13" markerHeight="13" orient="auto">
                  <path d="M 0 0 L 10 5 L 0 10 z" fill="var(--text-secondary)" />
                </marker>
              </defs>

              {documentedOnlyEdges.map((e) => {
                const a = layout.pos[e.source];
                const b = layout.pos[e.target];
                if (!a || !b) return null;
                const x1 = a.x + NODE_W, y1 = a.y + NODE_H / 2;
                const x2 = b.x, y2 = b.y + NODE_H / 2;
                return (
                  <g key={`documented-${e.source}-${e.target}`} opacity={!selected || e.source === selected || e.target === selected ? 1 : 0.18}>
                    <title>{e.source_name} to {e.target_name}: documented relationship; no trace-backed observed calls.</title>
                    <path
                      d={`M ${x1} ${y1} C ${x1 + 70} ${y1}, ${x2 - 70} ${y2}, ${x2} ${y2}`}
                      fill="none"
                      stroke="var(--text-secondary)"
                      strokeWidth="2"
                      strokeDasharray="7 5"
                      strokeLinecap="round"
                      markerEnd="url(#arrow)"
                    />
                    <text x={(x1 + x2) / 2} y={(y1 + y2) / 2 - 8} textAnchor="middle" fontSize="12" fontWeight="600" fill="var(--text-secondary)">
                      Documented
                    </text>
                  </g>
                );
              })}

              {edges.map((e) => {
                const a = layout.pos[e.source];
                const b = layout.pos[e.target];
                if (!a || !b) return null;
                const x1 = a.x + NODE_W, y1 = a.y + NODE_H / 2;
                const x2 = b.x, y2 = b.y + NODE_H / 2;
                const color = e.error_rate >= 0.05 ? "var(--status-critical)" : e.error_rate >= 0.02 ? "var(--status-warning)" : "var(--status-success)";
                const touch = !selected || e.source === selected || e.target === selected;
                return (
                  <g key={e.source + "-" + e.target} opacity={touch ? 1 : 0.18}>
                    <title>
                      {e.source_name} to {e.target_name}: observed in {num(e.call_count)} trace-backed calls;
                      confidence {Math.round(e.confidence * 100)}% (trace coverage);
                      last observed {fmtDateTime(e.last_observed_at)}.
                      {e.documented ? " Also documented." : " Not documented."}
                    </title>
                    <path
                      d={`M ${x1} ${y1} C ${x1 + 70} ${y1}, ${x2 - 70} ${y2}, ${x2} ${y2}`}
                      fill="none"
                      stroke={color}
                      strokeWidth={1.8 + 4.5 * (e.call_count / maxCalls)}
                      strokeLinecap="round"
                      markerEnd="url(#arrow)"
                    />
                    <text x={(x1 + x2) / 2} y={(y1 + y2) / 2 - 8} textAnchor="middle" fontSize="12" fontWeight="600" fill="var(--text-primary)">
                      {num(e.call_count)} calls · {Math.round(e.confidence * 100)}% confidence
                      {e.documented ? " · documented" : ""}
                    </text>
                    <text x={(x1 + x2) / 2} y={(y1 + y2) / 2 + 8} textAnchor="middle" fontSize="10" fill="var(--muted)">
                      Last observed {fmtDateTime(e.last_observed_at)}
                    </text>
                  </g>
                );
              })}

              {nodes.map((n) => {
                const p = layout.pos[n.id];
                const hh = healthById[n.id];
                const status = hh && hh.total_requests > 0 ? hh.status : "Unknown";
                const col = STATUS_COLORS[status] || STATUS_COLORS.Unknown;
                const isSel = selected === n.id;
                const isBlast = blast.includes(n.id);
                const dim = selected && !related.has(n.id) && !isBlast;
                const anomalies = anomalyCountById[n.id] || 0;
                return (
                  <g
                    key={n.id}
                    opacity={dim ? 0.3 : 1}
                    style={{ cursor: "pointer" }}
                    onClick={(ev) => {
                      ev.stopPropagation();
                      onSelect(isSel ? null : n.id);
                    }}
                  >
                    <rect
                      x={p.x}
                      y={p.y}
                      width={NODE_W}
                      height={NODE_H}
                      rx="14"
                      fill={col.fill}
                      stroke={isBlast ? "var(--status-critical)" : isSel ? "var(--accent-blue)" : col.stroke}
                      strokeWidth={isSel ? 4 : isBlast ? 3 : 2}
                      strokeDasharray={isBlast ? "6 4" : undefined}
                    />
                    <text x={p.x + NODE_W / 2} y={p.y + 25} textAnchor="middle" fontSize="14" fontWeight="700" fill="var(--text-primary)">
                      {n.name}
                    </text>
                    <text x={p.x + NODE_W / 2} y={p.y + 44} textAnchor="middle" fontSize="11.5" fill={anomalies ? "var(--status-critical)" : "var(--muted)"}>
                      {anomalies ? `${anomalies} anomalies` : status}
                    </text>
                  </g>
                );
              })}
            </svg>
          </div>
        )}
        <div className="legend">
          <span><span className="dash" />Documented relationship</span>
          <span><span className="dot" style={{ background: "var(--status-success)" }} />Trace-backed observed relationship</span>
          <span><span className="dot" style={{ background: "var(--status-success)" }} />Healthy</span>
          <span><span className="dot" style={{ background: "var(--status-warning)" }} />Warning</span>
          <span><span className="dot" style={{ background: "var(--status-critical)" }} />Critical</span>
          <span><span className="dash" />Would be affected if the selected service fails</span>
        </div>
      </Panel>

      {sel && (
        <details className="dependency-impact" key={sel.id} defaultOpen>
          <summary>Impact analysis · {sel.name}</summary>
          <div className="impact">
            <div className="impact-top">
              <span className={"badge " + (h && h.total_requests > 0 ? h.status : "Unknown")}>{h && h.total_requests > 0 ? h.status : "No traffic"}</span>
              <span className="muted">{h ? num(h.total_requests) : 0} requests · p95 {h ? Math.round(h.p95_response_time_ms) : 0} ms · {anomalyCountById[sel.id] || 0} anomalies</span>
            </div>

            <h4>It calls (depends on)</h4>
            <div className="chips">
              {graph.out[sel.id].length === 0 ? <span className="muted">Nothing. It is independent.</span> :
                graph.out[sel.id].map((id) => <button key={id} className="chip-btn" onClick={() => onSelect(id)}>{nameOf(id)}</button>)}
            </div>

            <h4>It is called by</h4>
            <div className="chips">
              {graph.inn[sel.id].length === 0 ? <span className="muted">No other service calls it.</span> :
                graph.inn[sel.id].map((id) => <button key={id} className="chip-btn" onClick={() => onSelect(id)}>{nameOf(id)}</button>)}
            </div>

            <div className={"blast " + (blast.length ? "danger" : "safe")}>
              <b>If {sel.name} fails:</b>{" "}
              {blast.length === 0
                ? "no other service is affected."
                : `${blast.length} ${blast.length === 1 ? "service" : "services"} can be affected (${blast.map(nameOf).join(", ")}).`}
            </div>
          </div>
        </details>
      )}
      </div>

      <Panel
        title="Most critical services"
        desc="Ranked by services that depend on each service."
        className="critical-services-panel"
      >
        {ranking.length === 0 ? (
          <div className="empty">No services available to rank.</div>
        ) : (
          <div className="rank-list">
            {ranking.map((r, i) => (
              <button key={r.id} className="rank-row" onClick={() => onSelect(r.id)}>
                <span className="rank">{i + 1}</span>
                <span className="rank-name">{r.name}</span>
                <span className="rank-count">{r.count} {r.count === 1 ? "dependent" : "dependents"}</span>
              </button>
            ))}
            <div className="hint-text">Select a service to view its impact.</div>
          </div>
        )}
      </Panel>
    </div>
  );
}

/* ================================================================== */
/* Anomalies and AI page                                               */
/* ================================================================== */
function Recommendation({ rec }) {
  return (
    <div className="rec">
      <div className={"prio-banner " + rec.priority}>
        <span>Priority</span>
        <b>{rec.priority}</b>
      </div>
      <h4><FileText size={15} /> Summary</h4>
      <p>{rec.summary}</p>
      <h4><Search size={15} /> Probable causes</h4>
      <ul>{rec.probable_causes.map((c, i) => <li key={i}>{c}</li>)}</ul>
      <h4><Globe size={15} /> Impact</h4>
      <p>{rec.impact}</p>
      <h4><Wrench size={15} /> Suggested fixes</h4>
      <ol>{rec.suggested_fixes.map((f, i) => <li key={i}>{f}</li>)}</ol>
    </div>
  );
}

export function AiPage({ anomalies, recs, aiStatus, analysisStatus, busyId, topBusy, aiError, onRecommend, onRecommendTop, selectedId, onSelect }) {
  const [filter, setFilter] = useState("all");
  const [visible, setVisible] = useState(5);
  const [expandedId, setExpandedId] = useState(null);

  const names = useMemo(() => [...new Set(anomalies.map((a) => a.service_name))].sort(), [anomalies]);
  const list = anomalies.filter((a) => filter === "all" || a.service_name === filter);
  const prioritized = anomalies.filter((a) => recs[a.id] && recs[a.id].priority);
  const highSeverityCount = prioritized.filter((a) => ["High", "Critical"].includes(recs[a.id].priority)).length;
  const modelStatus = analysisStatus?.ml?.status;
  const detectionStatus = modelStatus === "trained"
    ? "Model trained"
    : modelStatus === "not_trained" ? "Not trained" : "Checking...";
  const recommendationMode = !aiStatus
    ? "Checking..."
    : aiStatus.mode === "llm"
      ? `LLM${aiStatus.model ? ` · ${aiStatus.model}` : ""} (rule-based fallback)`
      : aiStatus.mode === "rule-based" ? "Rule-based" : aiStatus.mode;

  useEffect(() => {
    if (selectedId !== null && anomalies.some((a) => a.id === selectedId)) {
      setExpandedId(selectedId);
    }
  }, [selectedId, anomalies]);

  return (
    <div className="ai-dashboard">
      <div className="ai-summary-cards">
        <div className="ai-summary-card">
          <span>Total anomalies</span>
          <strong>{anomalies.length}</strong>
          <small>In the selected time range</small>
        </div>
        <div className="ai-summary-card" title="Severity is based on available recommendation priority labels.">
          <span>High severity anomalies</span>
          <strong>{prioritized.length ? highSeverityCount : "—"}</strong>
          <small>{prioritized.length} of {anomalies.length} have a recommendation priority</small>
        </div>
        <div className="ai-summary-card ai-detection-card">
          <span>Detection status</span>
          <strong>{detectionStatus}</strong>
          <small>{analysisStatus?.ml?.detection_run ? `${analysisStatus.ml.anomalies_detected} detected on last detection` : modelStatus ? "Refresh preserves stored anomalies; use the explicit ML detection workflow to run detection" : "Waiting for backend status"}</small>
        </div>
      </div>

      <div className="ai-toolbar">
        <div className="ai-filters">
          <label htmlFor="anomaly-service-filter">Service</label>
          <select
            id="anomaly-service-filter"
            value={filter}
            onChange={(e) => {
              setFilter(e.target.value);
              setVisible(5);
              setExpandedId(null);
            }}
          >
            <option value="all">All services</option>
            {names.map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
          <span className="chip"><Brain size={14} /> Detection: Isolation Forest</span>
          <span className="chip"><Bot size={14} /> Recommendations: {recommendationMode}</span>
        </div>
        <div className="ai-recommendation-action">
          <span>AI Recommendations</span>
          <button className="primary" disabled={topBusy || anomalies.length === 0} onClick={onRecommendTop}>
            {topBusy ? "Generating..." : <><Sparkles size={16} /> Get recommendations for top 5</>}
          </button>
        </div>
      </div>

      {aiError && <div className="notice error">Could not create the recommendation: {aiError}</div>}

      {anomalies.length === 0 ? (
        <Panel className="ai-anomalies-panel">
          <div className="empty">No stored anomalies were found in the selected time range. Use the explicit ML detection workflow to run detection.</div>
        </Panel>
      ) : (
        <Panel title="Detected anomalies" desc={`${list.length} unusual five-minute windows`} className="ai-anomalies-panel">
          {list.length === 0 ? (
            <div className="empty">No anomalies match this service.</div>
          ) : (
            <div className="ai-anomaly-list">
              {list.slice(0, visible).map((a) => {
                const rec = recs[a.id];
                const expanded = expandedId === a.id;
                return (
                  <div
                    key={a.id}
                    className={"ai-anomaly" + (expanded ? " expanded" : "")}
                  >
                    <button
                      type="button"
                      className="ai-anomaly-summary"
                      aria-expanded={expanded}
                      aria-controls={`ai-anomaly-detail-${a.id}`}
                      onClick={() => {
                        setExpandedId(expanded ? null : a.id);
                        onSelect(a.id);
                      }}
                    >
                      <div className="ai-anomaly-summary-main">
                        <div className="ai-anomaly-heading">
                          <b>{a.service_name}</b>
                          {rec ? <span className={"badge " + rec.priority}>{rec.priority}</span> : <span className="muted small">No recommendation</span>}
                          <span className="score-pill">Score {Number(a.score).toFixed(3)}</span>
                        </div>
                        <div className="arow-sub">
                          {fmtDateTime(a.window_start)} · {Math.round(a.avg_response_ms)} ms · {pct(a.error_rate, 0)} errors
                        </div>
                        <div className="meter"><span style={{ width: Math.min(100, a.score * 100) + "%" }} /></div>
                      </div>
                      <span className="ai-anomaly-toggle" aria-hidden="true">{expanded ? "−" : "+"}</span>
                    </button>
                    {expanded && (
                      <div className="ai-anomaly-content" id={`ai-anomaly-detail-${a.id}`}>
                        <p className="ai-detection-summary">
                          <b>Detection summary:</b> Isolation Forest flagged this five-minute traffic window; higher scores indicate a more unusual window.
                        </p>
                        <div className="ai-anomaly-metrics">
                          <div className="tile"><span>Average response</span><b>{Math.round(a.avg_response_ms)} ms</b></div>
                          <div className="tile"><span>Error rate</span><b>{pct(a.error_rate, 1)}</b></div>
                          <div className="tile"><span>Anomaly score</span><b>{Number(a.score).toFixed(3)}</b></div>
                        </div>
                        <div className="ai-recommendation">
                          <div className="ai-recommendation-title">Recommendation</div>
                          {!rec ? (
                            <div className="ai-recommendation-empty">
                              <span className="muted">Generate a recommendation to view the probable cause, impact, and suggested fix.</span>
                              <button className="primary" disabled={busyId === a.id} onClick={() => onRecommend(a.id, false)}>
                                {busyId === a.id ? "Generating..." : "Get recommendation"}
                              </button>
                            </div>
                          ) : (
                            <>
                              <Recommendation rec={rec} />
                              <div className="rec-foot">
                                <span className="muted small">
                                  Source: {rec.source}
                                  {rec.anomaly_occurrence_id != null
                                    ? ` · Occurrence #${rec.anomaly_occurrence_id}`
                                    : " · Occurrence not linked"}
                                </span>
                                <button className="small" disabled={busyId === a.id} onClick={() => onRecommend(a.id, true)}>
                                  {busyId === a.id ? "Regenerating..." : "Regenerate"}
                                </button>
                              </div>
                            </>
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
          {list.length > 5 && (
            <div style={{ textAlign: "center", marginTop: 12 }}>
              <button className="small" onClick={() => setVisible((count) => count < list.length ? list.length : 5)}>
                {visible < list.length ? `Show more (${list.length - visible} left)` : "Show less"}
              </button>
            </div>
          )}
        </Panel>
      )}

      <details className="ai-technical">
        <summary>ML detection settings and technical details</summary>
        <div className="ai-technical-content">
          <div><b>Detection method</b><span>Isolation Forest</span></div>
          <div><b>Analysis window</b><span>5 minutes</span></div>
          <div><b>Model status</b><span>{modelStatus || "Waiting for backend status"}</span></div>
          {analysisStatus?.ml && (
            <>
              <div><b>Detection run during refresh</b><span>{analysisStatus.ml.detection_run ? "Yes" : "No"}</span></div>
              <div><b>Anomalies found in last detection</b><span>{analysisStatus.ml.anomalies_detected ?? "Not run"}</span></div>
              <div><b>Stored anomaly records</b><span>{analysisStatus.ml.anomaly_records}</span></div>
              <div><b>Records updated on last refresh</b><span>{analysisStatus.ml.updated_records}</span></div>
            </>
          )}
          <div><b>Recommendation mode</b><span>{recommendationMode}</span></div>
          {aiStatus?.note && <p className="muted small">{aiStatus.note}</p>}
        </div>
      </details>
    </div>
  );
}


/* ================================================================== */
/* API Governance                                                      */
/* ================================================================== */
const CATEGORY_INFO = {
  dependency_drift: { label: "Dependency drift", icon: Network, hint: "Calls that differ from the documented architecture" },
  unused_api: { label: "Unused APIs", icon: Archive, hint: "Documented but never called" },
  broken_api: { label: "Broken APIs", icon: ServerCrash, hint: "Many server errors or 404 responses" },
  undocumented_api: { label: "Undocumented APIs", icon: FileQuestion, hint: "Called but missing from the catalog" },
  security: { label: "Security risks", icon: Lock, hint: "Risk signals found in the traffic" },
  performance: { label: "Performance", icon: Gauge, hint: "Slow endpoints (p95)" },
};
const CATEGORY_ORDER = Object.keys(CATEGORY_INFO);

function CatIcon({ k, size = 18 }) {
  const Icon = CATEGORY_INFO[k].icon;
  return <Icon size={size} />;
}
const STATE_ORDER = { Broken: 0, Undocumented: 1, Unused: 2, Active: 3 };

export function timeAgo(iso) {
  const d = parseUtc(iso);
  if (!d || isNaN(d)) return "-";
  const sec = Math.max(0, Math.round((Date.now() - d.getTime()) / 1000));
  if (sec < 60) return "just now";
  const min = Math.round(sec / 60);
  if (min < 60) return `${min} min ago`;
  const hr = Math.round(min / 60);
  if (hr < 48) return `${hr} h ago`;
  return `${Math.round(hr / 24)} days ago`;
}

function ScoreRing({ score, grade, size = 150 }) {
  const r = 54;
  const c = 2 * Math.PI * r;
  const color = score >= 80 ? "var(--status-success)" : score >= 60 ? "var(--status-warning)" : "var(--status-critical)";
  return (
    <div className="ring" style={{ width: size, height: size }}>
      <svg viewBox="0 0 140 140" width={size} height={size}>
        <circle cx="70" cy="70" r={r} fill="none" stroke="var(--border-subtle)" strokeWidth="12" />
        <circle
          cx="70" cy="70" r={r} fill="none" stroke={color} strokeWidth="12" strokeLinecap="round"
          strokeDasharray={`${(score / 100) * c} ${c}`} transform="rotate(-90 70 70)"
        />
      </svg>
      <div className="ring-center">
        <div className="ring-score" style={{ fontSize: size * 0.27 }}><CountUp value={score} /></div>
        <div className="ring-grade">Grade {grade}</div>
      </div>
    </div>
  );
}

function SeverityChips({ counts }) {
  return (
    <div className="sev-chips">
      {["Critical", "High", "Medium", "Low"].map((k) => (
        <span key={k} className={"badge " + k}>{counts[k] || 0} {k}</span>
      ))}
    </div>
  );
}

/* Overview par chhota summary */
export function GovernanceSummary({ report, onOpen }) {
  const scan = report && report.scan;
  return (
    <Panel
      title="Governance summary"
      className="overview-governance"
      right={<button className="small" onClick={onOpen}>Open governance</button>}
    >
      {!scan ? (
        <div className="empty">Governance scan is not set up yet. Open API Governance to set it up.</div>
      ) : (
        <div className="gov-glance">
          <ScoreRing score={scan.summary.score} grade={scan.summary.grade} size={84} />
          <div className="glance-body">
            <SeverityChips counts={scan.summary.by_severity} />
            <div className="glance-list">
              {scan.findings.slice(0, 3).map((f) => (
                <div key={f.id} className="glance-row">
                  <span className={"badge " + f.severity}>{f.severity}</span>
                  <span title={f.title}>{f.title}</span>
                </div>
              ))}
            </div>
            <div className="muted small">Last scan {timeAgo(scan.created_at)} ({scan.trigger})</div>
          </div>
        </div>
      )}
    </Panel>
  );
}

function DriftGraph({ architecture, countByService }) {
  const edges = architecture.edges;
  const used = new Set();
  edges.forEach((e) => {
    used.add(e.source);
    used.add(e.target);
  });
  const nodes = architecture.nodes.filter((n) => used.has(n.id));

  // Services ko gol ghere (ellipse) mein rakhte hain, taaki arrows aapas mein na uljhein
  const W = 940, H = 450, cx = W / 2, cy = H / 2, rx = 345, ry = 150, nw = 178, nh = 54;
  const pos = {};
  nodes.forEach((n, i) => {
    const a = -Math.PI / 2 + (2 * Math.PI * i) / Math.max(nodes.length, 1);
    pos[n.id] = { x: cx + rx * Math.cos(a), y: cy + ry * Math.sin(a) };
  });
  // Box ke kinare ka wo point jahan se arrow nikalna ya pahunchna hai
  const edgePoint = (from, to) => {
    const dx = to.x - from.x;
    const dy = to.y - from.y;
    const t = Math.min(nw / 2 / Math.abs(dx || 1e-6), nh / 2 / Math.abs(dy || 1e-6));
    return { x: from.x + dx * t, y: from.y + dy * t };
  };

  const style = {
    ok: { color: "var(--status-success)", dash: undefined, marker: "ok" },
    undocumented: { color: "var(--status-critical)", dash: "9 6", marker: "bad" },
    stale: { color: "var(--muted)", dash: "2 7", marker: "stale" },
    observed: { color: "var(--muted)", dash: undefined, marker: "stale" },
  };
  const markers = { ok: "var(--status-success)", bad: "var(--status-critical)", stale: "var(--muted)" };

  return (
    <div className="graph-wrap">
      <svg width="100%" style={{ maxWidth: W, display: "block", margin: "0 auto" }} viewBox={`0 0 ${W} ${H}`}>
        <defs>
          {Object.entries(markers).map(([k, c]) => (
            <marker key={k} id={"arr-" + k} viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse" markerWidth="14" markerHeight="14" orient="auto">
              <path d="M 0 0 L 10 5 L 0 10 z" fill={c} />
            </marker>
          ))}
        </defs>

        {edges.map((e) => {
          const a = pos[e.source];
          const b = pos[e.target];
          if (!a || !b) return null;
          const st = style[e.state] || style.observed;
          const p0 = edgePoint(a, b);
          const p1 = edgePoint(b, a);
          const dx = p1.x - p0.x;
          const dy = p1.y - p0.y;
          const len = Math.hypot(dx, dy) || 1;
          const bend = 0.1 * len;
          const qx = (p0.x + p1.x) / 2 - (dy / len) * bend;
          const qy = (p0.y + p1.y) / 2 + (dx / len) * bend;
          const lx = 0.25 * p0.x + 0.5 * qx + 0.25 * p1.x;
          const ly = 0.25 * p0.y + 0.5 * qy + 0.25 * p1.y;
          const label =
            e.state === "stale" ? "documented, never called" : e.state === "undocumented" ? `${num(e.calls)} calls, not documented` : `${num(e.calls)} calls`;
          return (
            <g key={e.source + "-" + e.target}>
              <path
                d={`M ${p0.x} ${p0.y} Q ${qx} ${qy} ${p1.x} ${p1.y}`}
                fill="none" stroke={st.color} strokeWidth="3" strokeDasharray={st.dash} strokeLinecap="round"
                markerEnd={`url(#arr-${st.marker})`}
              />
              <text
                x={lx} y={ly - 5} textAnchor="middle" fontSize="12" fontWeight="700"
                fill={st.marker === "stale" ? "var(--muted)" : st.color}
                stroke="var(--bg-hover)" strokeWidth="5" strokeLinejoin="round" paintOrder="stroke"
              >
                {label}
              </text>
            </g>
          );
        })}

        {nodes.map((n) => {
          const p = pos[n.id];
          const cnt = countByService[n.name] || 0;
          return (
            <g key={n.id}>
              <rect x={p.x - nw / 2} y={p.y - nh / 2} width={nw} height={nh} rx="14" fill="var(--bg-card)" stroke={cnt ? "var(--status-critical)" : "var(--status-success)"} strokeWidth="2.5" />
              <text x={p.x} y={p.y - 3} textAnchor="middle" fontSize="14" fontWeight="700" fill="var(--text-primary)">{n.name}</text>
              <text x={p.x} y={p.y + 16} textAnchor="middle" fontSize="11.5" fill={cnt ? "var(--status-critical)" : "var(--muted)"}>
                {cnt ? `${cnt} ${cnt === 1 ? "finding" : "findings"}` : "no findings"}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

export function GovernancePage({ status, report, scans, busy, error, token, onTokenChange, onScan, onSeed, onRemoveSeed }) {
  const [cat, setCat] = useState("all");
  const [visible, setVisible] = useState(5);
  const [invVisible, setInvVisible] = useState(10);

  const scan = report && report.scan;
  const findings = scan ? scan.findings : [];
  const filtered = findings.filter((f) => cat === "all" || f.category === cat);
  const countByService = useMemo(() => {
    const m = {};
    findings.forEach((f) => {
      if (f.service) m[f.service] = (m[f.service] || 0) + 1;
    });
    return m;
  }, [findings]);
  const inventory = useMemo(
    () => (scan ? [...scan.inventory].sort((a, b) => STATE_ORDER[a.state] - STATE_ORDER[b.state]) : []),
    [scan]
  );

  if (!report || !report.setup || !scan) {
    return (
      <Panel title="Set up API governance" desc="The scan needs two documents to compare with the logs">
        <p className="lead">
          Governance means comparing <b>what should happen</b> (the documented APIs and the documented architecture) with{" "}
          <b>what really happens</b> (your logs). This simulated system has no such documents, so one click creates demo ones.
        </p>
        <ul className="plain">
          <li><b>API catalog:</b> the list of officially documented APIs of every service.</li>
          <li><b>Documented architecture:</b> which service is allowed to call which.</li>
          <li><b>A little extra simulated traffic</b> with realistic problems: a broken endpoint, a login attack pattern and an unexpected caller.</li>
        </ul>
        <AdminTokenBar
          token={token}
          onTokenChange={onTokenChange}
          hint="Required to seed demo data or run a manual governance scan."
        />
        {error && <div className="notice error">{error}</div>}
        <button className="primary" disabled={busy || !token} onClick={onSeed}>
          {busy ? "Setting up..." : <><Sparkles size={16} /> Set up demo data and run the first scan</>}
        </button>
      </Panel>
    );
  }

  const s = scan.summary;
  const highSeverityFindings = (s.by_severity.Critical || 0) + (s.by_severity.High || 0);
  return (
    <div className="governance-dashboard">
      <AdminTokenBar
        token={token}
        onTokenChange={onTokenChange}
        hint="Required for manual governance scans and demo data actions."
      />
      {error && <div className="notice error">{error}</div>}

      <div className="governance-summary-layout">
        <div className="governance-summary-group">
          <div className="gov-summary-cards">
            <div className="gov-summary-card gov-score-card">
              <div className="gov-card-title">Governance score</div>
              <ScoreRing score={s.score} grade={s.grade} size={76} />
            </div>
            <div className="gov-summary-card">
              <div className="gov-card-title">Total findings</div>
              <div className="gov-summary-value">{s.total_findings}</div>
            </div>
            <div className="gov-summary-card">
              <div className="gov-card-title">High severity findings</div>
              <div className="gov-summary-value">{highSeverityFindings}</div>
              <div className="muted small">Critical + High</div>
            </div>
          </div>
          <div className="gov-severity-counts">
            <span className="muted small">Severity counts</span>
            <SeverityChips counts={s.by_severity} />
          </div>
        </div>

        <Panel title="Autonomous scanning" className="gov-autonomous-panel">
          <div className="auto-line">
            <span className={"status-dot " + (status && status.auto_scan_enabled ? "on" : "off")} />
            {status && status.auto_scan_enabled ? `On: every ${status.auto_scan_minutes} min` : "Off: manual scans only"}
          </div>
          <div className="muted small">Last scan {timeAgo(scan.created_at)} ({scan.trigger})</div>
          <div className="scan-list">
            {scans.slice(0, 5).map((x) => (
              <div key={x.id} className="scan-row">
                <span>{timeAgo(x.created_at)}</span>
                <span className="muted">{x.trigger}</span>
                <b>{x.score}</b>
              </div>
            ))}
          </div>
          <button
            className="primary"
            disabled={busy || !token}
            title={token ? "Run a manual governance scan now" : "Enter MONITORING_ADMIN_TOKEN above first"}
            onClick={onScan}
          >
            {busy ? "Scanning..." : <><Play size={15} /> Run scan now</>}
          </button>
        </Panel>
      </div>

      <div className="cat-tiles">
        <button className={"cat-tile" + (cat === "all" ? " active" : "")} onClick={() => { setCat("all"); setVisible(5); }}>
          <span className="cat-icon"><ListChecks size={20} /></span>
          <span className="cat-name">All findings</span>
          <b>{findings.length}</b>
        </button>
        {CATEGORY_ORDER.map((k) => (
          <button key={k} className={"cat-tile" + (cat === k ? " active" : "") + (s.by_category[k] ? "" : " zero")} title={CATEGORY_INFO[k].hint}
            onClick={() => { setCat(cat === k ? "all" : k); setVisible(5); }}>
            <span className="cat-icon"><CatIcon k={k} size={20} /></span>
            <span className="cat-name">{CATEGORY_INFO[k].label}</span>
            <b>{s.by_category[k] || 0}</b>
          </button>
        ))}
      </div>

      <Panel title="Findings" className="gov-findings-panel">
        {filtered.length === 0 ? (
          <div className="empty">No findings in this category.</div>
        ) : (
          <div className="findings">
            {filtered.slice(0, visible).map((f) => (
              <div key={f.id} className={"finding sev-" + f.severity}>
                <div className="finding-head">
                  <span className={"badge " + f.severity}>{f.severity}</span>
                  <span className="cat-chip"><CatIcon k={f.category} size={14} /> {CATEGORY_INFO[f.category].label}</span>
                  {f.service && <span className="muted small">{f.service}</span>}
                </div>
                <div className="finding-title">{f.title}</div>
                <details className="finding-more">
                  <summary>Details and recommendation</summary>
                  <div className="finding-detail">{f.detail}</div>
                  <div className="finding-fix"><b>How to fix:</b> {f.recommendation}</div>
                </details>
              </div>
            ))}
          </div>
        )}
        {filtered.length > 5 && (
          <div style={{ textAlign: "center", marginTop: 12 }}>
            <button className="small" onClick={() => setVisible((count) => count < filtered.length ? filtered.length : 5)}>
              {visible < filtered.length ? `Show more (${filtered.length - visible} left)` : "Show less"}
            </button>
          </div>
        )}
      </Panel>

      <details className="gov-collapsible">
        <summary>Documented vs real architecture</summary>
        <div className="gov-collapsible-content">
          <div className="gov-drift-summary">
            <div className="gov-drift-metric">
              <span>Architecture drift</span>
              <strong>{s.drift_percent === null ? "-" : s.drift_percent + "%"}</strong>
            </div>
            <div className="kv"><span>Dependencies</span><b>{s.dependencies_observed} observed / {s.dependencies_documented} documented</b></div>
            <div className="kv"><span>APIs</span><b>{s.apis_observed} observed / {s.apis_documented} documented</b></div>
          </div>
          <Panel
            title="Architecture comparison"
            desc="Green: documented and used. Red dashed: used but not documented. Grey dotted: documented but never used."
            className="gov-architecture-panel"
          >
            <DriftGraph architecture={scan.architecture} countByService={countByService} />
            <div className="legend">
              <span><span className="line ok" />Documented and used</span>
              <span><span className="line bad" />Used but not documented</span>
              <span><span className="line stale" />Documented but never used</span>
            </div>
          </Panel>
        </div>
      </details>

      <details className="gov-collapsible">
        <summary>API inventory ({inventory.length})</summary>
        <div className="gov-collapsible-content">
          <Panel title="API inventory" desc="Every API found in the catalog or in the logs, and what state it is in" className="gov-inventory-panel">
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Service</th><th>API</th><th>Calls</th><th>Error rate</th><th>p95</th><th>Documented</th><th>State</th>
                  </tr>
                </thead>
                <tbody>
                  {inventory.slice(0, invVisible).map((i) => (
                    <tr key={i.service + i.method + i.endpoint}>
                      <td><b>{i.service}</b></td>
                      <td><span className="method">{i.method}</span> <code>{i.endpoint}</code></td>
                      <td>{num(i.calls)}</td>
                      <td>{pct(i.error_rate, 1)}</td>
                      <td>{Math.round(i.p95_ms)} ms</td>
                      <td>{i.documented === null ? "-" : i.documented ? "Yes" : "No"}</td>
                      <td><span className={"badge " + i.state}>{i.state}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {inventory.length > invVisible && (
              <div className="gov-inventory-more">
                <button className="small" onClick={() => setInvVisible((v) => v + 10)}>Show more ({inventory.length - invVisible} left)</button>
              </div>
            )}
          </Panel>
        </div>
      </details>

      <div className="gov-foot">
        <span className="muted small">
          Security findings are risk signals found in the traffic logs. This is not a vulnerability scanner.
        </span>
        <button
          className="small"
          disabled={busy || !token}
          title={token ? "Remove seeded demo catalog and architecture" : "Enter MONITORING_ADMIN_TOKEN above first"}
          onClick={onRemoveSeed}
        >
          Remove demo data
        </button>
      </div>
    </div>
  );
}