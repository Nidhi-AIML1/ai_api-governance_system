import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { BarChart3, Brain, Inbox, Network, RefreshCw, Scale, Sparkles } from "lucide-react";
import { api, fmtDate, isRealService, pickInterval } from "./api.js";
import {
  AiPage,
  AnomaliesByService,
  DemoControls,
  DependencyGraph,
  EndpointTable,
  Explain,
  FailureAlertPopup,
  getFailureAlertKey,
  GovernancePage,
  GovernanceSummary,
  HealthDonut,
  HealthTable,
  IncidentHistoryPanel,
  MlPanel,
  MonitoringOverview,
  MonitoringPanel,
  NAV,
  Pipeline,
  Sidebar,
  ResponseTimeSummary,
  StatCards,
  TopAnomalies,
  TrendCharts,
  UptimePanel,
} from "./components.jsx";

const RANGES = [
  { key: "all", label: "All data" },
  { key: "24", label: "Last 24 hours", hours: 24 },
  { key: "168", label: "Last 7 days", hours: 168 },
  { key: "720", label: "Last 30 days", hours: 720 },
];

const PAGE_INFO = {
  overview: {
    title: "Overview",
    sub: "A quick summary of your whole microservice platform",
  },
  monitoring: {
    title: "Monitoring",
    sub: "Speed, errors and health of every service",
  },
  graph: {
    title: "Dependencies",
    sub: "Which service calls which, and what breaks if one fails",
  },
  governance: {
    title: "API Governance",
    sub: "Documented architecture compared with what really happens",
  },
  ai: {
    title: "Anomalies and AI",
    sub: "Unusual behaviour found by machine learning, explained by AI",
  },
};

function pageFromHash() {
  const h = window.location.hash.replace("#", "");
  return NAV.some((n) => n.key === h) ? h : "overview";
}

function getMonitoringCycleState(cycle) {
  if (!cycle || cycle.status === "not_run") return "not_run";
  if (cycle.status === "running") return "running";
  if (cycle.status === "no_endpoints") return "completed";
  if (
    cycle.status !== "completed" ||
    cycle.apis_checked < cycle.configured_endpoints
  ) {
    return "incomplete";
  }
  return "completed";
}

function wait(milliseconds) {
  return new Promise((resolve) => window.setTimeout(resolve, milliseconds));
}

export default function App() {
  const [page, setPage] = useState(pageFromHash());
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [range, setRange] = useState("all");
  const [refreshKey, setRefreshKey] = useState(0);
  const [refreshing, setRefreshing] = useState(true);
  const [lastUpdated, setLastUpdated] = useState(null);
  const refreshInFlight = useRef(false);
  const refreshPending = useRef(false);
  const nextRefreshSilentRef = useRef(false);
  const monitoringRunInFlight = useRef(false);

  const [summary, setSummary] = useState(null);
  const [services, setServices] = useState([]);
  const [monitoring, setMonitoring] = useState(null);
  const [monitoringIncidents, setMonitoringIncidents] = useState([]);
  const [monitoringUptime, setMonitoringUptime] = useState([]);
  const [monitoringRunState, setMonitoringRunState] = useState("not_run");
  const [monitoringRunError, setMonitoringRunError] = useState("");
  const [monitorAdminToken, setMonitorAdminToken] = useState(
    () => window.sessionStorage.getItem("monitoringAdminToken") || ""
  );
  const [monitoringEndpoints, setMonitoringEndpoints] = useState([]);
  const [monitoringHistory, setMonitoringHistory] = useState(null);
  const [monitoringConfigBusy, setMonitoringConfigBusy] = useState(false);
  const [monitoringConfigError, setMonitoringConfigError] = useState("");
  const [analysisStatus, setAnalysisStatus] = useState(null);
  const [dataRange, setDataRange] = useState(null);
  const [health, setHealth] = useState([]);
  const [graph, setGraph] = useState({ nodes: [], edges: [] });
  const [anomalies, setAnomalies] = useState([]);
  const [recs, setRecs] = useState({});
  const [aiStatus, setAiStatus] = useState(null);

  const [selectedId, setSelectedId] = useState(null);
  const [series, setSeries] = useState([]);
  const [endpoints, setEndpoints] = useState([]);
  const [seriesLoading, setSeriesLoading] = useState(false);

  const [govStatus, setGovStatus] = useState(null);
  const [govReport, setGovReport] = useState(null);
  const [govScans, setGovScans] = useState([]);
  const [govBusy, setGovBusy] = useState(false);
  const [govError, setGovError] = useState("");

  const [selectedNode, setSelectedNode] = useState(null);
  const [selectedAnomaly, setSelectedAnomaly] = useState(null);

  const [backendError, setBackendError] = useState("");
  const [busyId, setBusyId] = useState(null);
  const [topBusy, setTopBusy] = useState(false);
  const [aiError, setAiError] = useState("");

  // ML workflow state
  const [mlTrainBusy, setMlTrainBusy] = useState(false);
  const [mlDetectBusy, setMlDetectBusy] = useState(false);
  const [mlTrainResult, setMlTrainResult] = useState(null);
  const [mlDetectResult, setMlDetectResult] = useState(null);
  const [mlDetectionHistory, setMlDetectionHistory] = useState(null);
  const [mlHistoryLoading, setMlHistoryLoading] = useState(false);
  const [mlError, setMlError] = useState("");

  // Demo controls state (Fail/Recover Payment)
  const [demoBusy, setDemoBusy] = useState("");
  const [demoStatus, setDemoStatus] = useState("");
  const [demoError, setDemoError] = useState("");
  const [dismissedFailureKey, setDismissedFailureKey] = useState("");

  const monitoringHistoryRef = useRef(monitoringHistory);
  monitoringHistoryRef.current = monitoringHistory;
  const mlDetectionHistoryRef = useRef(mlDetectionHistory);
  mlDetectionHistoryRef.current = mlDetectionHistory;

  function navigate(key) {
    setPage(key);
    window.location.hash = key;
    window.scrollTo({ top: 0 });
  }

  // ---------------------------------------------------------------------------
  // Core data load: runs after any refresh trigger (range change, refreshKey bump,
  // or explicit call). Does NOT require a monitoring token.
  // ---------------------------------------------------------------------------
  useEffect(() => {
    if (refreshInFlight.current) {
      refreshPending.current = true;
      return;
    }
    const isSilent = nextRefreshSilentRef.current;
    nextRefreshSilentRef.current = false;
    refreshInFlight.current = true;
    if (!isSilent) {
      setRefreshing(true);
      setBackendError("");
    }
    (async () => {
      try {
        // analytics-only: reads current state, no governance scan, no monitoring cycle
        const analysis = await api("/dashboard/analytics-only");
        const latestRange = await api("/analytics/data-range");
        const activeHours = range === "all" ? latestRange.hours_span || 720 : Number(range);
        const hoursQuery = range === "all"
          ? (latestRange.hours_span ? `?hours=${latestRange.hours_span}` : "")
          : `?hours=${Number(range)}`;
        const anomalyHoursQuery = range === "all"
          ? (latestRange.hours_span ? `?hours=${latestRange.hours_span}&limit=500` : "?limit=500")
          : `?hours=${Number(range)}&limit=500`;

        const curEndpointId = monitoringHistoryRef.current?.endpointId;
        const hasLoadedHistory = mlDetectionHistoryRef.current !== null;

        const calls = [
          api(`/analytics/summary${hoursQuery}`),
          api(`/analytics/health${hoursQuery}`),
          api("/graph"),
          analysis.ml.status === "trained"
            ? api(`/ml/anomalies${anomalyHoursQuery}`)
            : Promise.resolve([]),
          api("/ai/status"),
          api("/ai/recommendations?limit=200"),
          api("/governance/status"),
          api("/governance/report"),
          api("/governance/scans?limit=8"),
          api("/monitoring/latest"),
          api("/monitoring/incidents?limit=50").catch(() => []),
          api(`/monitoring/uptime${range === "all" ? "" : `?hours=${Number(range)}`}`).catch(() => []),
          api("/services"),
          monitorAdminToken
            ? api("/monitoring/endpoints", { headers: { Authorization: `Bearer ${monitorAdminToken}` } }).catch(() => [])
            : Promise.resolve(null),
          hasLoadedHistory
            ? api("/ml/detection-history?limit=10").catch(() => null)
            : Promise.resolve(null),
          curEndpointId && monitorAdminToken
            ? api(`/monitoring/endpoints/${curEndpointId}/history`, { headers: { Authorization: `Bearer ${monitorAdminToken}` } }).catch(() => null)
            : Promise.resolve(null),
        ];

        const [
          nextSummary,
          nextHealth,
          nextGraph,
          nextAnomalies,
          nextAiStatus,
          nextRecommendations,
          nextGovStatus,
          nextGovReport,
          nextGovScans,
          latestMonitoring,
          nextIncidents,
          nextUptime,
          registeredServices,
          nextEndpoints,
          nextDetectionHistory,
          nextEndpointHistory,
        ] = await Promise.all(calls);

        setAnalysisStatus(analysis);
        setDataRange(latestRange);
        setSummary(nextSummary);
        setMonitoring(latestMonitoring);
        setMonitoringIncidents(Array.isArray(nextIncidents) ? nextIncidents : []);
        setMonitoringUptime(Array.isArray(nextUptime) ? nextUptime : []);
        setMonitoringRunState(getMonitoringCycleState(latestMonitoring));
        setServices(registeredServices);
        setHealth(nextHealth);
        setGraph(nextGraph);
        setAnomalies(nextAnomalies);
        setAiStatus(nextAiStatus);
        setRecs(Object.fromEntries(
          nextRecommendations.map((item) => [item.anomaly_id, item])
        ));
        setGovStatus(nextGovStatus);
        setGovReport(nextGovReport);
        setGovScans(nextGovScans);
        if (nextEndpoints !== null) {
          setMonitoringEndpoints(nextEndpoints);
        }
        if (nextDetectionHistory !== null) {
          setMlDetectionHistory(nextDetectionHistory);
        }
        if (nextEndpointHistory !== null && curEndpointId) {
          setMonitoringHistory({ endpointId: curEndpointId, rows: nextEndpointHistory });
        }
        setBackendError("");
        setLastUpdated(new Date());
      } catch (e) {
        setBackendError(e.message || "The backend refresh failed.");
      } finally {
        refreshInFlight.current = false;
        if (refreshPending.current) {
          refreshPending.current = false;
          setRefreshKey((key) => key + 1);
        } else {
          monitoringRunInFlight.current = false;
          setRefreshing(false);
        }
      }
    })();
  }, [range, refreshKey, monitorAdminToken]);

  useEffect(() => {
    if (!monitorAdminToken) {
      setMonitoringEndpoints([]);
      setMonitoringConfigError("");
      return;
    }
    api("/monitoring/endpoints", {
      headers: { Authorization: `Bearer ${monitorAdminToken}` },
    })
      .then(setMonitoringEndpoints)
      .catch((error) => {
        setMonitoringEndpoints([]);
        setMonitoringConfigError(error.message);
      });
  }, [monitorAdminToken]);

  useEffect(() => {
    if (
      monitoringRunState !== "running" ||
      !monitoring?.cycle_id ||
      monitoringRunInFlight.current
    ) {
      return undefined;
    }

    let cancelled = false;
    let timer;
    const pollLatestCycle = async () => {
      try {
        const latest = await api("/monitoring/latest");
        if (cancelled) return;
        setMonitoring(latest);
        const nextState = getMonitoringCycleState(latest);
        setMonitoringRunState(nextState);
        if (nextState === "running") {
          timer = window.setTimeout(pollLatestCycle, 1000);
        }
      } catch (error) {
        if (cancelled) return;
        setMonitoringRunError(
          `Could not check monitoring cycle status: ${error.message}`
        );
        setMonitoringRunState("incomplete");
      }
    };

    timer = window.setTimeout(pollLatestCycle, 1000);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [monitoringRunState, monitoring?.cycle_id]);

  function updateMonitorAdminToken(value) {
    setMonitorAdminToken(value);
    if (value) window.sessionStorage.setItem("monitoringAdminToken", value);
    else window.sessionStorage.removeItem("monitoringAdminToken");
  }

  async function waitForMonitoringCycle(previousCycleId, expectedCycleId = null) {
    for (let attempt = 0; attempt < 120; attempt += 1) {
      const latest = await api("/monitoring/latest");
      const isTargetCycle = expectedCycleId
        ? latest.cycle_id === expectedCycleId
        : latest.cycle_id && latest.cycle_id !== previousCycleId;

      if (isTargetCycle) {
        setMonitoring(latest);
        setMonitoringRunState(getMonitoringCycleState(latest));
        if (latest.status !== "running") return latest;
      }
      await wait(1000);
    }
    throw new Error("The cycle did not reach a confirmed final state before polling timed out.");
  }

  // 15-second silent auto-refresh so Overview, Monitoring, and Dependencies stay current
  // without flickering or clearing form inputs.
  useEffect(() => {
    const timer = setInterval(() => {
      if (refreshInFlight.current || monitoringRunInFlight.current) return;
      nextRefreshSilentRef.current = true;
      setRefreshKey((key) => key + 1);
    }, 15000);
    return () => clearInterval(timer);
  }, []);

  // ---------------------------------------------------------------------------
  // Refresh: runs a live /monitoring/run check first (when token is available),
  // then reloads all analytics and dashboard data.
  // ---------------------------------------------------------------------------
  async function refreshAll() {
    if (refreshInFlight.current || monitoringRunInFlight.current) return;
    monitoringRunInFlight.current = true;
    setRefreshing(true);
    setMonitoringRunError("");
    if (monitorAdminToken) {
      setMonitoringRunState("running");
      try {
        const cycle = await api("/monitoring/run", {
          method: "POST",
          headers: { Authorization: `Bearer ${monitorAdminToken}` },
        });
        setMonitoring(cycle);
        setMonitoringRunState(getMonitoringCycleState(cycle));
      } catch (error) {
        setMonitoringRunError(
          `Monitoring check failed (${error.message}). Showing reloaded dashboard data.`
        );
        setMonitoringRunState(getMonitoringCycleState(monitoring));
      }
    } else {
      setMonitoringRunError(
        "Enter MONITORING_ADMIN_TOKEN to run a live probe on Refresh; reloaded saved data."
      );
    }
    monitoringRunInFlight.current = false;
    setRefreshKey((key) => key + 1);
  }

  async function triggerPaymentDemo(action) {
    if (demoBusy || monitoringRunInFlight.current) return;
    setDemoBusy(action);
    setDemoStatus("");
    setDemoError("");
    try {
      const res = await fetch(`http://127.0.0.1:8002/${action}`, { method: "POST" });
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }
      const data = await res.json();
      setDemoStatus(
        action === "fail"
          ? `payment-service set to FAILED (${data.reason || "simulated outage"}).`
          : "payment-service set to HEALTHY (recovered)."
      );
      await refreshAll();
    } catch (error) {
      setDemoError(
        `Could not call payment-service /${action} (${error.message}). Ensure demo_services.py is running on port 8002.`
      );
    } finally {
      setDemoBusy("");
    }
  }

  // ---------------------------------------------------------------------------
  // Run Monitoring: triggers a live probe cycle then reloads analytics.
  // Requires the monitoring admin token (unchanged from previous behavior).
  // ---------------------------------------------------------------------------
  async function runMonitoringRefresh() {
    if (
      monitoringRunInFlight.current ||
      refreshInFlight.current ||
      monitoringRunState === "running"
    ) {
      return;
    }
    if (!monitorAdminToken) {
      setMonitoringRunError("Enter the monitoring admin token on the Monitoring page before running endpoint checks.");
      return;
    }
    monitoringRunInFlight.current = true;
    setRefreshing(true);
    setMonitoringRunError("");
    setMonitoringRunState("running");
    const previousCycleId = monitoring?.cycle_id || null;
    try {
      let cycle;
      try {
        cycle = await api("/monitoring/run", {
          method: "POST",
          headers: { Authorization: `Bearer ${monitorAdminToken}` },
        });
      } catch (requestError) {
        if (/^HTTP \d{3}\b/.test(requestError.message || "")) {
          throw requestError;
        }
        try {
          cycle = await waitForMonitoringCycle(previousCycleId);
          setMonitoringRunError(
            "The run response was interrupted; showing the saved cycle results."
          );
        } catch (pollError) {
          throw new Error(
            `${requestError.message || "The monitoring request failed."} ` +
            `Latest-cycle polling failed: ${pollError.message}`
          );
        }
      }

      if (cycle.status === "running") {
        setMonitoring(cycle);
        setMonitoringRunState("running");
        cycle = await waitForMonitoringCycle(previousCycleId, cycle.cycle_id);
      }
      setMonitoring(cycle);
      setMonitoringRunState(getMonitoringCycleState(cycle));
      setRefreshKey((key) => key + 1);
    } catch (error) {
      setMonitoringRunError(error.message || "The monitoring cycle failed.");
      setMonitoringRunState(
        /^HTTP (401|403|503)\b/.test(error.message || "")
          ? getMonitoringCycleState(monitoring)
          : "incomplete"
      );
      monitoringRunInFlight.current = false;
      setRefreshing(false);
    }
  }

  async function saveMonitoredEndpoint(data) {
    setMonitoringConfigBusy(true);
    setMonitoringConfigError("");
    try {
      await api(`/services/${data.service_id}/monitored-endpoints`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${monitorAdminToken}`,
        },
        body: JSON.stringify(data),
      });
      setMonitoringEndpoints(await api("/monitoring/endpoints", {
        headers: { Authorization: `Bearer ${monitorAdminToken}` },
      }));
      return true;
    } catch (error) {
      setMonitoringConfigError(error.message);
      return false;
    } finally {
      setMonitoringConfigBusy(false);
    }
  }

  async function registerMonitoredService(data) {
    setMonitoringConfigBusy(true);
    setMonitoringConfigError("");
    try {
      const registered = await api("/monitoring/register", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${monitorAdminToken}`,
        },
        body: JSON.stringify(data),
      });
      try {
        const [registeredServices, configuredEndpoints] = await Promise.all([
          api("/services"),
          api("/monitoring/endpoints", {
            headers: { Authorization: `Bearer ${monitorAdminToken}` },
          }),
        ]);
        setServices(registeredServices);
        setMonitoringEndpoints(configuredEndpoints);
      } catch (error) {
        setMonitoringConfigError(
          `Registration succeeded, but the service and endpoint lists could not be reloaded: ${error.message}`
        );
      }
      return registered;
    } catch (error) {
      setMonitoringConfigError(error.message);
      return null;
    } finally {
      setMonitoringConfigBusy(false);
    }
  }

  async function loadMonitoringHistory(endpointId) {
    setMonitoringConfigBusy(true);
    setMonitoringConfigError("");
    try {
      const rows = await api(`/monitoring/endpoints/${endpointId}/history`, {
        headers: { Authorization: `Bearer ${monitorAdminToken}` },
      });
      setMonitoringHistory({ endpointId, rows });
    } catch (error) {
      setMonitoringConfigError(error.message);
    } finally {
      setMonitoringConfigBusy(false);
    }
  }

  // Governance autonomous scan history is also reflected without an explicit refresh.
  const loadGovernance = useCallback(() => {
    api("/governance/status").then(setGovStatus).catch(() => setGovStatus(null));
    api("/governance/report").then(setGovReport).catch(() => setGovReport(null));
    api("/governance/scans?limit=8").then(setGovScans).catch(() => setGovScans([]));
  }, []);

  useEffect(() => {
    const timer = setInterval(loadGovernance, 60000);
    return () => clearInterval(timer);
  }, [loadGovernance]);

  async function govAction(request) {
    setGovBusy(true);
    setGovError("");
    try {
      await request();
      setRefreshKey((k) => k + 1);
    } catch (e) {
      setGovError(e.message);
    } finally {
      setGovBusy(false);
    }
  }
  const adminHeaders = () => ({
    Authorization: `Bearer ${monitorAdminToken}`,
  });
  const runScan = () => govAction(() => api("/governance/scan", {
    method: "POST",
    headers: adminHeaders(),
  }));
  const seedDemo = () => govAction(() => api("/governance/seed-demo", {
    method: "POST",
    headers: adminHeaders(),
  }));
  const removeDemo = () => govAction(() => api("/governance/seed-demo", {
    method: "DELETE",
    headers: adminHeaders(),
  }));

  // ---------------------------------------------------------------------------
  // ML workflow: train and detect are explicit user actions only.
  // They are never triggered automatically on page load or refresh.
  // ---------------------------------------------------------------------------
  async function mlTrain() {
    if (mlTrainBusy || mlDetectBusy) return;
    if (!monitorAdminToken) {
      setMlError("Enter the monitoring admin token on the Monitoring page before training or detecting.");
      return;
    }
    setMlTrainBusy(true);
    setMlError("");
    setMlTrainResult(null);
    try {
      const result = await api("/ml/train", {
        method: "POST",
        headers: adminHeaders(),
      });
      setMlTrainResult(result);
      // Reload analysisStatus so the model-status indicator updates
      const ao = await api("/dashboard/analytics-only");
      setAnalysisStatus(ao);
    } catch (e) {
      setMlError(e.message || "Training failed.");
    } finally {
      setMlTrainBusy(false);
    }
  }

  async function mlDetect() {
    if (mlTrainBusy || mlDetectBusy) return;
    if (!monitorAdminToken) {
      setMlError("Enter the monitoring admin token on the Monitoring page before training or detecting.");
      return;
    }
    setMlDetectBusy(true);
    setMlError("");
    setMlDetectResult(null);
    try {
      const result = await api("/ml/detect", {
        method: "POST",
        headers: adminHeaders(),
      });
      setMlDetectResult(result);
      // Reload anomalies and analytics state so the page reflects new detections
      setRefreshKey((k) => k + 1);
    } catch (e) {
      setMlError(e.message || "Detection failed.");
    } finally {
      setMlDetectBusy(false);
    }
  }

  async function mlLoadHistory() {
    if (mlTrainBusy || mlDetectBusy) return;
    setMlHistoryLoading(true);
    setMlError("");
    try {
      const history = await api("/ml/detection-history?limit=10");
      setMlDetectionHistory(history);
    } catch (e) {
      setMlError(e.message || "Failed to load detection history.");
    } finally {
      setMlHistoryLoading(false);
    }
  }

  // 2) Charts and endpoint details follow the selected time range and service.
  const hours = range === "all" ? dataRange?.hours_span || 720 : Number(range);
  const rangeLabel = RANGES.find((r) => r.key === range).label;

  // 3) Keep the selected service data current after a refresh or range change.
  useEffect(() => {
    if (selectedId === null) return;
    if (series.length === 0) {
      setSeriesLoading(true);
    }
    api(`/analytics/services/${selectedId}/timeseries?hours=${hours}&interval_minutes=${pickInterval(hours)}`)
      .then(setSeries)
      .catch(() => setSeries([]))
      .finally(() => setSeriesLoading(false));
    api(`/analytics/services/${selectedId}/endpoints?hours=${hours}`)
      .then(setEndpoints)
      .catch(() => setEndpoints([]));
  }, [selectedId, hours, refreshKey]);

  const realHealth = useMemo(() => health.filter((h) => isRealService(h.service_name)), [health]);
  const realAnomalies = useMemo(() => anomalies.filter((a) => isRealService(a.service_name)), [anomalies]);

  useEffect(() => {
    if (selectedId === null && realHealth.length > 0) {
      const withData = realHealth.find((h) => h.total_requests > 0) || realHealth[0];
      setSelectedId(withData.service_id);
    }
  }, [realHealth, selectedId]);

  useEffect(() => {
    if (!realAnomalies.some((anomaly) => anomaly.id === selectedAnomaly)) {
      setSelectedAnomaly(realAnomalies[0]?.id ?? null);
    }
  }, [realAnomalies, selectedAnomaly]);

  const graphData = useMemo(() => {
    const nodes = graph.nodes.filter((n) => isRealService(n.name));
    const ids = new Set(nodes.map((n) => n.id));
    const edges = graph.edges.filter((e) => ids.has(e.source) && ids.has(e.target));
    const documentedEdges = (graph.documented_edges || []).filter(
      (e) => ids.has(e.source) && ids.has(e.target)
    );
    return { nodes, edges, documentedEdges };
  }, [graph]);

  const healthById = useMemo(() => Object.fromEntries(realHealth.map((h) => [h.service_id, h])), [realHealth]);

  const anomalyCountById = useMemo(() => {
    const m = {};
    realAnomalies.forEach((a) => (m[a.service_id] = (m[a.service_id] || 0) + 1));
    return m;
  }, [realAnomalies]);

  const anomalyCounts = useMemo(() => {
    const m = {};
    realAnomalies.forEach((a) => (m[a.service_name] = (m[a.service_name] || 0) + 1));
    return Object.entries(m)
      .map(([name, count]) => ({ name, count }))
      .sort((a, b) => b.count - a.count);
  }, [realAnomalies]);

  const selectedService = realHealth.find((h) => h.service_id === selectedId);
  const serviceAnomalies = realAnomalies.filter((a) => a.service_id === selectedId);
  const recCount = realAnomalies.filter((a) => recs[a.id]).length;

  function openAnomaly(id) {
    setSelectedAnomaly(id);
    navigate("ai");
  }

  async function recommend(id, force) {
    setBusyId(id);
    setAiError("");
    try {
      const rec = await api(`/ai/recommend/${id}?force=${force}`, { method: "POST" });
      setRecs((r) => ({ ...r, [id]: rec }));
    } catch (e) {
      setAiError(e.message);
    } finally {
      setBusyId(null);
    }
  }

  async function recommendTop() {
    setTopBusy(true);
    setAiError("");
    try {
      const list = await api("/ai/recommend-top?limit=5", { method: "POST" });
      setRecs((r) => ({ ...r, ...Object.fromEntries(list.map((x) => [x.anomaly_id, x])) }));
    } catch (e) {
      setAiError(e.message);
    } finally {
      setTopBusy(false);
    }
  }

  useEffect(() => {
    if (!getFailureAlertKey(monitoring)) {
      setDismissedFailureKey("");
    }
  }, [monitoring]);

  const info = PAGE_INFO[page];
  const dataText = dataRange?.first_log ? `Data: ${fmtDate(dataRange.first_log)} to ${fmtDate(dataRange.last_log)}` : "";
  const anyBusy = refreshing || mlTrainBusy || mlDetectBusy || monitoringRunState === "running";

  return (
    <div className={"app" + (sidebarCollapsed ? " sidebar-collapsed" : "")}>
      <Sidebar
        page={page}
        onNavigate={navigate}
        connected={!backendError && summary !== null}
        dataText={dataText}
        collapsed={sidebarCollapsed}
        onToggle={() => setSidebarCollapsed((collapsed) => !collapsed)}
      />

      <main className="main">
        <header className={"page-head" + (page === "overview" ? " overview-head" : page === "monitoring" ? " monitoring-head" : page === "graph" ? " dependencies-head" : page === "governance" ? " governance-head" : page === "ai" ? " ai-head" : "")}>
          <div>
            <h1>{info.title}</h1>
            <p>{info.sub}</p>
          </div>
          <div className="controls">
            {(page === "overview" || page === "monitoring") && (
              <select
                value={range}
                disabled={anyBusy}
                onChange={(e) => setRange(e.target.value)}
              >
                {RANGES.map((r) => <option key={r.key} value={r.key}>{r.label}</option>)}
              </select>
            )}
            {lastUpdated && (
              <span className="muted small">Last updated: {lastUpdated.toLocaleString("en-IN")}</span>
            )}
            <button
              className="primary"
              disabled={anyBusy || Boolean(demoBusy)}
              title="Run live endpoint checks (/monitoring/run) and reload all dashboard data"
              onClick={refreshAll}
            >
              <RefreshCw
                size={16}
                className={refreshing ? "spin" : ""}
              />{" "}
              {refreshing ? "Refreshing..." : "Refresh"}
            </button>
          </div>
        </header>

        {backendError && (
          <div className="notice error">
            Cannot reach the backend ({backendError}). Is the server running? Open http://127.0.0.1:8000/docs to check.
          </div>
        )}
        {analysisStatus?.ml?.status === "not_trained" && page === "ai" && (
          <div className="notice error">
            No trained ML model found. Use the Train Model button below to train it.
          </div>
        )}

        {page === "overview" && (
          <div className="page overview-page">
            <Pipeline
              steps={[
                { icon: Inbox, tag: "Collect", title: "Logs collected", value: summary ? summary.total_requests : null, unit: "calls", color: "var(--chart-blue)" },
                { icon: BarChart3, tag: "Monitor", title: "Services monitored", value: realHealth.length, unit: "services", color: "var(--chart-teal)" },
                { icon: Network, tag: "Map", title: "Links mapped", value: graphData.edges.length, unit: "links", color: "var(--chart-amber)" },
                { icon: Brain, tag: "Detect", title: "Anomalies detected", value: realAnomalies.length, unit: "by ML", color: "var(--chart-coral)" },
                { icon: Sparkles, tag: "Advise", title: "AI advice", value: recCount, unit: "generated", color: "var(--accent-blue)" },
                { icon: Scale, tag: "Govern", title: "Governance issues", value: govReport && govReport.scan ? govReport.scan.summary.total_findings : null, unit: "found", color: "var(--accent-teal)" },
              ]}
            />

            <StatCards summary={summary} serviceCount={realHealth.length} anomalyCount={realAnomalies.length} />
            <DemoControls
              onTrigger={triggerPaymentDemo}
              busy={demoBusy}
              statusMessage={demoStatus}
              errorMessage={demoError}
            />
            <MonitoringOverview
              summary={monitoring}
              cycleState={monitoringRunState}
              cycleError={monitoringRunError}
              services={services}
              graph={graphData}
              uptime={monitoringUptime}
            />
            <IncidentHistoryPanel incidents={monitoringIncidents} limit={10} title="Recent Incident History" />

            <div className="overview-primary-grid">
              <GovernanceSummary report={govReport} onOpen={() => navigate("governance")} />
              <HealthDonut rows={realHealth} compact />
            </div>

            <details className="overview-details">
              <summary>View detailed analytics</summary>
              <div className="overview-detail-content">
                <ResponseTimeSummary summary={summary} />
                <div className="overview-detail-grid">
                  <AnomaliesByService counts={anomalyCounts} />
                  <TopAnomalies items={realAnomalies.slice(0, 5)} recs={recs} onOpen={openAnomaly} />
                </div>
              </div>
            </details>
          </div>
        )}

        {page === "monitoring" && (
          <div className="page monitoring-page">
            <p className="monitoring-intro">Live endpoint checks are shown separately from historical, ingested and simulated traffic.</p>
            <MonitoringPanel
              services={services.filter((service) => isRealService(service.name))}
              summary={monitoring}
              cycleState={monitoringRunState}
              cycleError={monitoringRunError}
              endpoints={monitoringEndpoints}
              token={monitorAdminToken}
              onTokenChange={updateMonitorAdminToken}
              onRegisterService={registerMonitoredService}
              onSaveEndpoint={saveMonitoredEndpoint}
              onLoadHistory={loadMonitoringHistory}
              history={monitoringHistory}
              busy={monitoringConfigBusy}
              error={monitoringConfigError}
              onRunMonitoring={runMonitoringRefresh}
              monitoringRunning={monitoringRunState === "running" || monitoringRunInFlight.current}
            />
            <UptimePanel rows={monitoringUptime} />
            <IncidentHistoryPanel incidents={monitoringIncidents} limit={50} />
            <HealthTable rows={realHealth} selectedId={selectedId} onSelect={setSelectedId} rangeLabel={rangeLabel} />
            <TrendCharts
              series={series}
              anomalies={serviceAnomalies}
              services={realHealth}
              selectedId={selectedId}
              onSelect={setSelectedId}
              loading={seriesLoading}
            />
            <EndpointTable rows={endpoints} serviceName={selectedService?.service_name} />
          </div>
        )}

        {page === "graph" && (
          <div className="page dependencies-page">
            <p className="dependencies-intro">Select a service in the map or ranking to inspect its dependencies and impact.</p>
            <DependencyGraph
              nodes={graphData.nodes}
              edges={graphData.edges}
              documentedEdges={graphData.documentedEdges}
              healthById={healthById}
              anomalyCountById={anomalyCountById}
              selected={selectedNode}
              onSelect={setSelectedNode}
            />
          </div>
        )}

        {page === "governance" && (
          <div className="page governance-page">
            <p className="governance-intro">Compare documented APIs and architecture with observed service traffic.</p>
            <GovernancePage
              status={govStatus}
              report={govReport}
              scans={govScans}
              busy={govBusy}
              error={govError}
              token={monitorAdminToken}
              onTokenChange={updateMonitorAdminToken}
              onScan={runScan}
              onSeed={seedDemo}
              onRemoveSeed={removeDemo}
            />
          </div>
        )}

        {page === "ai" && (
          <div className="page ai-page">
            <p className="ai-intro">Review unusual five-minute traffic windows and their recommendations.</p>
            <MlPanel
              analysisStatus={analysisStatus}
              token={monitorAdminToken}
              onTokenChange={updateMonitorAdminToken}
              trainBusy={mlTrainBusy}
              detectBusy={mlDetectBusy}
              trainResult={mlTrainResult}
              detectResult={mlDetectResult}
              detectionHistory={mlDetectionHistory}
              historyLoading={mlHistoryLoading}
              mlError={mlError}
              onTrain={mlTrain}
              onDetect={mlDetect}
              onLoadHistory={mlLoadHistory}
            />
            <AiPage
              anomalies={realAnomalies}
              recs={recs}
              aiStatus={aiStatus}
              analysisStatus={analysisStatus}
              busyId={busyId}
              topBusy={topBusy}
              aiError={aiError}
              onRecommend={recommend}
              onRecommendTop={recommendTop}
              selectedId={selectedAnomaly}
              onSelect={setSelectedAnomaly}
            />
          </div>
        )}

        <footer className="footer">AI-Powered API and Microservice Governance Engine</footer>
      </main>

      <FailureAlertPopup
        summary={monitoring}
        services={services}
        graph={graphData}
        dismissedKey={dismissedFailureKey}
        onDismiss={setDismissedFailureKey}
        onOpenMonitoring={() => navigate("monitoring")}
      />
    </div>
  );
}
