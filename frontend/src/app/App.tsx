import {
  ArrowDownUp,
  ArrowRight,
  BadgeCheck,
  BarChart3,
  BellRing,
  Check,
  ChevronRight,
  CircleHelp,
  Clock3,
  Download,
  FileCheck2,
  FileSpreadsheet,
  FileText,
  LockKeyhole,
  LogOut,
  Moon,
  ShieldCheck,
  Sun,
  TableProperties,
  Upload,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api, refreshCsrf } from "../api/client";
import { Dropzone } from "../components/Dropzone";
import { DuplicatesPanel } from "../components/DuplicatesPanel";
import { RecordDrawer } from "../components/RecordDrawer";
import { ResultsTable } from "../components/ResultsTable";
import { ComparisonSetup } from "../features/ComparisonSetup";
import type { ComparisonConfig, ComparisonRecord, Dataset, DuplicateGroup, Job, Preflight, Profile } from "../types";

type Side = "a" | "b";
type Category = "added" | "removed" | "modified" | "unchanged" | "ambiguous" | "duplicates";
type AuthState = { authenticated: boolean; mode: "local" | "hosted"; username?: string; role?: string };

const categories: { id: Category; label: string; description: string }[] = [
  { id: "modified", label: "Modified", description: "Matched records with changed fields" },
  { id: "added", label: "Added", description: "Records found only in the new dataset" },
  { id: "removed", label: "Removed", description: "Records found only in the previous dataset" },
  { id: "unchanged", label: "Unchanged", description: "Matched records with no configured differences" },
  { id: "ambiguous", label: "Needs review", description: "Rows that cannot be paired safely" },
  { id: "duplicates", label: "Duplicates", description: "Repeated source rows and matching keys" },
];

function initialConfig(): ComparisonConfig {
  return {
    config_version: 1,
    matching: { mode: "unique_key", key_columns: [], column_mapping: {} },
    normalization: {
      trim_whitespace: true,
      case_insensitive_columns: [],
      null_equals_empty: false,
      unicode_normalization: "NFC",
      column_types: {},
      date_formats: {},
      timezone_policy: "preserve",
      decimal_places: {},
    },
    comparison: {
      included_columns: [],
      ignore_columns: [],
      numeric_tolerances: {},
      detect_exact_duplicates: true,
      detect_duplicate_keys: true,
      fuzzy_matching: false,
    },
    fuzzy: {
      blocking_columns: [],
      candidate_columns: [],
      score_threshold: 90,
      ambiguity_margin: 5,
      candidate_limit: 5,
      max_block_size: 100,
      max_total_comparisons: 250_000,
    },
  };
}

function stageLabel(stage: string) {
  const labels: Record<string, string> = {
    queued: "Waiting for a worker",
    loading_datasets: "Reading source files",
    key_scan_a: "Checking previous keys",
    key_scan_b: "Checking updated keys",
    field_compare: "Comparing configured fields",
    write_results: "Writing paged results",
    finalizing: "Checking result totals",
    completed: "Comparison complete",
    cancellation_requested: "Finishing cancellation",
    cancelled: "Comparison cancelled",
    failed: "Comparison failed",
    interrupted: "Comparison interrupted by restart",
  };
  return labels[stage] ?? stage.replaceAll("_", " ");
}

function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB"];
  let value = bytes / 1024;
  let unit = units[0];
  for (let index = 0; value >= 1024 && index < units.length - 1; index += 1) {
    value /= 1024;
    unit = units[index + 1];
  }
  return `${value.toFixed(1)} ${unit}`;
}

export function App() {
  const [auth, setAuth] = useState<AuthState | null>(null);
  const [starting, setStarting] = useState(true);
  const [loginBusy, setLoginBusy] = useState(false);
  const [loginError, setLoginError] = useState<string | null>(null);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [datasetA, setDatasetA] = useState<Dataset | null>(null);
  const [datasetB, setDatasetB] = useState<Dataset | null>(null);
  const [savedDatasets, setSavedDatasets] = useState<Dataset[]>([]);
  const [uploading, setUploading] = useState<Record<Side, boolean>>({ a: false, b: false });
  const [uploadErrors, setUploadErrors] = useState<Record<Side, string | null>>({ a: null, b: null });
  const [config, setConfig] = useState<ComparisonConfig | null>(null);
  const [preflight, setPreflight] = useState<Preflight | null>(null);
  const [preflightBusy, setPreflightBusy] = useState(false);
  const [startingComparison, setStartingComparison] = useState(false);
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [profileBusy, setProfileBusy] = useState(false);
  const [job, setJob] = useState<Job | null>(null);
  const [recentJobs, setRecentJobs] = useState<Job[]>([]);
  const [category, setCategory] = useState<Category>("modified");
  const [cursorStack, setCursorStack] = useState<(string | undefined)[]>([undefined]);
  const [records, setRecords] = useState<ComparisonRecord[]>([]);
  const [duplicateGroups, setDuplicateGroups] = useState<DuplicateGroup[]>([]);
  const [resultsTotal, setResultsTotal] = useState(0);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [resultsLoading, setResultsLoading] = useState(false);
  const [resultsError, setResultsError] = useState<string | null>(null);
  const [refreshVersion, setRefreshVersion] = useState(0);
  const [selectedRecord, setSelectedRecord] = useState<ComparisonRecord | null>(null);
  const [drawerBusy, setDrawerBusy] = useState(false);
  const [exportFormat, setExportFormat] = useState<"csv" | "json" | "html">("html");
  const [exportBusy, setExportBusy] = useState(false);
  const [exportMessage, setExportMessage] = useState<string | null>(null);
  const [downloadUrl, setDownloadUrl] = useState<string | null>(null);
  const [theme, setTheme] = useState<"light" | "dark">(() => (localStorage.getItem("datatwin-theme") === "dark" ? "dark" : "light"));
  const [showLoginHelp, setShowLoginHelp] = useState(false);
  const currentCursor = cursorStack.at(-1);
  const comparisonBusy = startingComparison || job?.status === "queued" || job?.status === "running" || job?.status === "cancel_requested";

  useEffect(() => {
    let live = true;
    void (async () => {
      try {
        const session = await api.auth.me();
        if (!live) return;
        setAuth(session);
        if (session.mode === "local" || session.authenticated) {
          await refreshCsrf();
          const [savedProfiles, datasets, comparisons] = await Promise.all([
            api.profiles(), api.listDatasets(), api.comparisons(10),
          ]);
          if (live) {
            setProfiles(savedProfiles);
            setSavedDatasets(datasets);
            setRecentJobs(comparisons.items);
          }
        }
      } catch (error) {
        if (live) setLoginError(error instanceof Error ? error.message : "DataTwin could not start.");
      } finally {
        if (live) setStarting(false);
      }
    })();
    return () => { live = false; };
  }, []);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("datatwin-theme", theme);
  }, [theme]);

  useEffect(() => {
    setConfig(datasetA && datasetB ? initialConfig() : null);
    setPreflight(null);
    setJob(null);
    setRecords([]);
    setDuplicateGroups([]);
    setSelectedRecord(null);
    setDownloadUrl(null);
    setExportMessage(null);
  }, [datasetA?.id, datasetB?.id]);

  useEffect(() => {
    if (!job?.id || !["queued", "running", "cancel_requested"].includes(job.status)) return;
    let active = true;
    let timer: number | undefined;
    const poll = async () => {
      try {
        const fresh = await api.job(job.id);
        if (!active) return;
        setJob(fresh);
        setRecentJobs((items) => [fresh, ...items.filter((item) => item.id !== fresh.id)].slice(0, 10));
        if (["queued", "running", "cancel_requested"].includes(fresh.status)) {
          timer = window.setTimeout(poll, 1200);
        }
      } catch (error) {
        if (active) setResultsError(error instanceof Error ? error.message : "Could not refresh comparison status.");
        if (active) timer = window.setTimeout(poll, 2500);
      }
    };
    timer = window.setTimeout(poll, 500);
    return () => { active = false; if (timer) window.clearTimeout(timer); };
  }, [job?.id, job?.status]);

  useEffect(() => {
    if (job?.status === "completed") {
      setCategory("modified");
      setCursorStack([undefined]);
      setRefreshVersion((value) => value + 1);
    }
  }, [job?.id, job?.status]);

  useEffect(() => {
    if (!job || job.status !== "completed") return;
    let live = true;
    setResultsLoading(true);
    setResultsError(null);
    if (category === "duplicates") {
      void api.duplicates(job.id, currentCursor).then((page) => {
        if (!live) return;
        setDuplicateGroups(page.items);
        setResultsTotal(page.total);
        setNextCursor(page.next_cursor);
        setRecords([]);
      }).catch((error) => {
        if (live) setResultsError(error instanceof Error ? error.message : "Could not load duplicate groups.");
      }).finally(() => { if (live) setResultsLoading(false); });
    } else {
      void api.results(job.id, category, currentCursor).then((page) => {
        if (!live) return;
        setRecords(page.items);
        setResultsTotal(page.total);
        setNextCursor(page.next_cursor);
        setDuplicateGroups([]);
      }).catch((error) => {
        if (live) setResultsError(error instanceof Error ? error.message : "Could not load comparison results.");
      }).finally(() => { if (live) setResultsLoading(false); });
    }
    return () => { live = false; };
  }, [job?.id, job?.status, category, currentCursor, refreshVersion]);

  const counts = job?.summary?.counts ?? {};
  const incompleteRows = (counts.ambiguous_a ?? 0) + (counts.ambiguous_b ?? 0);
  const resultCategories = useMemo(() => categories.map((item) => ({
    ...item,
    count: item.id === "duplicates" ? counts.duplicate_groups ?? 0 : item.id === "ambiguous" ? incompleteRows : counts[item.id] ?? 0,
  })), [counts, incompleteRows]);
  const filesReady = Boolean(datasetA && datasetB);
  const hasMatchingKey = Boolean(config?.matching.key_columns.length && config.matching.key_columns.every((key) => Boolean(config.matching.column_mapping[key] ?? key)));
  const workflowStep = job?.status === "completed" ? 3 : filesReady ? 2 : 1;

  function scrollToSection(id: string) {
    document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function resetComparison() {
    if (comparisonBusy) return;
    setDatasetA(null);
    setDatasetB(null);
    setConfig(null);
    setPreflight(null);
    setJob(null);
    setRecords([]);
    setDuplicateGroups([]);
    setSelectedRecord(null);
    setDownloadUrl(null);
    setExportMessage(null);
    setResultsError(null);
    scrollToSection("workbench");
  }

  async function handleLogin(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setLoginBusy(true);
    setLoginError(null);
    try {
      const result = await api.auth.login(username, password);
      setAuth({ ...result, mode: "hosted" });
      setPassword("");
      setProfiles(await api.profiles());
    } catch (error) {
      setLoginError(error instanceof Error ? error.message : "Sign-in failed.");
    } finally {
      setLoginBusy(false);
    }
  }

  async function handleLogout() {
    try {
      await api.auth.logout();
      setAuth({ authenticated: false, mode: "hosted" });
      setDatasetA(null);
      setDatasetB(null);
      setJob(null);
      setConfig(null);
      setSelectedRecord(null);
    } catch (error) {
      setResultsError(error instanceof Error ? error.message : "Could not sign out.");
    }
  }

  async function uploadFile(file: File, side: Side) {
    setUploading((current) => ({ ...current, [side]: true }));
    setUploadErrors((current) => ({ ...current, [side]: null }));
    try {
      const dataset = await api.upload(file);
      setSavedDatasets((items) => [dataset, ...items.filter((item) => item.id !== dataset.id)]);
      if (side === "a") setDatasetA(dataset);
      else setDatasetB(dataset);
    } catch (error) {
      setUploadErrors((current) => ({ ...current, [side]: error instanceof Error ? error.message : "The file could not be uploaded." }));
    } finally {
      setUploading((current) => ({ ...current, [side]: false }));
    }
  }

  async function removeDataset(side: Side) {
    const dataset = side === "a" ? datasetA : datasetB;
    if (!dataset || comparisonBusy) return;
    if (!window.confirm(`Remove ${dataset.filename} from this DataTwin workspace?`)) return;
    setUploadErrors((current) => ({ ...current, [side]: null }));
    try {
      await api.deleteDataset(dataset.id);
      setSavedDatasets((items) => items.filter((item) => item.id !== dataset.id));
      if (side === "a") setDatasetA(null);
      else setDatasetB(null);
    } catch (error) {
      setUploadErrors((current) => ({ ...current, [side]: error instanceof Error ? error.message : "The dataset could not be removed." }));
    }
  }

  function updateConfig(next: ComparisonConfig) {
    setConfig(next);
    setPreflight(null);
  }

  async function runPreflight() {
    if (!datasetA || !datasetB || !config) return;
    setPreflightBusy(true);
    setPreflight(null);
    setResultsError(null);
    try {
      setPreflight(await api.preflight(datasetA.id, datasetB.id, config));
    } catch (error) {
      setResultsError(error instanceof Error ? error.message : "Preflight could not be completed.");
    } finally {
      setPreflightBusy(false);
    }
  }

  async function startComparison() {
    if (!datasetA || !datasetB || !config || !preflight?.can_compare) return;
    setStartingComparison(true);
    setResultsError(null);
    setSelectedRecord(null);
    setRecords([]);
    setDuplicateGroups([]);
    setCategory("modified");
    setCursorStack([undefined]);
    try {
      const created = await api.createComparison(datasetA.id, datasetB.id, config);
      const createdJob = await api.job(created.id);
      setJob(createdJob);
      setRecentJobs((items) => [createdJob, ...items.filter((item) => item.id !== createdJob.id)].slice(0, 10));
    } catch (error) {
      setResultsError(error instanceof Error ? error.message : "The comparison could not be started.");
    } finally {
      setStartingComparison(false);
    }
  }

  async function openRecord(record: ComparisonRecord) {
    if (!job) return;
    setDrawerBusy(true);
    try {
      const result = await api.detail(job.id, record.record_id);
      setSelectedRecord(result.record);
    } catch (error) {
      setResultsError(error instanceof Error ? error.message : "Could not load this record.");
    } finally {
      setDrawerBusy(false);
    }
  }

  async function saveDecision(body: { record_id: string; decision: string; selected_values?: Record<string, unknown>; comment?: string; idempotency_key: string }) {
    if (!job) return;
    setDrawerBusy(true);
    try {
      await api.decision(job.id, body);
      const refreshed = await api.detail(job.id, body.record_id);
      setSelectedRecord(refreshed.record);
      setRefreshVersion((value) => value + 1);
    } catch (error) {
      throw error;
    } finally {
      setDrawerBusy(false);
    }
  }

  async function saveProfile(name: string) {
    if (!config) return;
    setProfileBusy(true);
    try {
      const profile = await api.saveProfile(name, config);
      setProfiles((items) => [...items, profile].sort((a, b) => a.name.localeCompare(b.name)));
    } catch (error) {
      setResultsError(error instanceof Error ? error.message : "The profile could not be saved.");
    } finally {
      setProfileBusy(false);
    }
  }

  async function exportReport() {
    if (!job) return;
    setExportBusy(true);
    setExportMessage("Preparing your report…");
    setDownloadUrl(null);
    try {
      const created = await api.createExport(job.id, exportFormat);
      const limit = Date.now() + 10 * 60 * 1000;
      let status = await api.exportStatus(created.id);
      while (status.status === "queued" || status.status === "running") {
        if (Date.now() > limit) throw new Error("The report is taking longer than expected. You can try again later.");
        await new Promise((resolve) => window.setTimeout(resolve, 1200));
        status = await api.exportStatus(created.id);
      }
      if (status.status !== "completed" || !status.download_url) throw new Error("DataTwin could not finish this report.");
      setDownloadUrl(status.download_url);
      setExportMessage("Your report is ready.");
    } catch (error) {
      setExportMessage(error instanceof Error ? error.message : "The report could not be created.");
    } finally {
      setExportBusy(false);
    }
  }

  async function cancelJob() {
    if (!job) return;
    try {
      await api.cancel(job.id);
      setJob((current) => current ? { ...current, status: "cancel_requested", stage: "cancellation_requested" } : current);
    } catch (error) {
      setResultsError(error instanceof Error ? error.message : "The comparison could not be cancelled.");
    }
  }

  function chooseCategory(next: Category) {
    setCategory(next);
    setCursorStack([undefined]);
    setNextCursor(null);
  }

  const previousPage = useCallback(() => setCursorStack((stack) => stack.length > 1 ? stack.slice(0, -1) : stack), []);
  const nextPage = useCallback(() => {
    if (nextCursor) setCursorStack((stack) => [...stack, nextCursor]);
  }, [nextCursor]);

  if (starting) {
    return <div className="app-starting" role="status"><span className="spinner" /> Opening your DataTwin workspace…</div>;
  }

  if (!auth) {
    return <main className="login-page"><section className="login-card" role="alert"><h1>DataTwin could not connect</h1><p className="muted">{loginError ?? "The local service is not responding."}</p><button className="button button--primary button--wide" type="button" onClick={() => window.location.reload()}>Try again</button></section></main>;
  }

  if (auth?.mode === "hosted" && !auth.authenticated) {
    return (
      <main className="login-page">
        <div className="login-brand"><div className="brand-mark"><ArrowDownUp size={21} aria-hidden="true" /></div><span>DataTwin</span></div>
        <section className="login-card">
          <div className="login-card__icon"><LockKeyhole size={22} aria-hidden="true" /></div>
          <span className="eyebrow">SECURE WORKSPACE</span>
          <h1>Welcome back</h1>
          <p className="muted">Sign in to access your organization’s datasets and comparison history.</p>
          <form onSubmit={(event) => void handleLogin(event)}>
            <label htmlFor="login-username">Username</label>
            <input id="login-username" autoComplete="username" value={username} onChange={(event) => setUsername(event.target.value)} required />
            <label htmlFor="login-password">Password</label>
            <input id="login-password" type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} required />
            {loginError && <p className="field-error" role="alert">{loginError}</p>}
            <button className="button button--primary button--wide" type="submit" disabled={loginBusy}>{loginBusy ? "Signing in…" : "Sign in"}<ArrowRight size={16} aria-hidden="true" /></button>
          </form>
          <button className="text-button" type="button" onClick={() => setShowLoginHelp((value) => !value)}><CircleHelp size={15} aria-hidden="true" /> Need access?</button>
          {showLoginHelp && <p className="login-help">Ask your DataTwin administrator to create an account. Public registration is disabled.</p>}
          <p className="privacy-note"><ShieldCheck size={15} aria-hidden="true" /> Your sign-in is protected with a secure session.</p>
        </section>
      </main>
    );
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a className="brand" href="#top" aria-label="DataTwin home"><div className="brand-mark"><ArrowDownUp size={20} aria-hidden="true" /></div><span>DataTwin</span><span className="brand-version">WORKBENCH</span></a>
        <div className="sidebar__label">WORKSPACE</div>
        <nav aria-label="Workspace navigation" className="side-nav">
          <button className="side-nav__item side-nav__item--active" type="button" aria-label="Compare datasets" onClick={() => scrollToSection("workbench")}><TableProperties size={17} aria-hidden="true" /><span>Compare datasets</span></button>
          <button className={`side-nav__item ${job?.status === "completed" ? "" : "side-nav__item--muted"}`} type="button" aria-label="Results and review" onClick={() => scrollToSection("results")} disabled={job?.status !== "completed"}><BarChart3 size={17} aria-hidden="true" /><span>Results & review</span>{job?.status === "completed" && incompleteRows > 0 && <span className="nav-count">{incompleteRows.toLocaleString()}</span>}</button>
          {recentJobs.length > 0 && <button className="side-nav__item" type="button" aria-label="Recent history" onClick={() => scrollToSection("history-heading")}><Clock3 size={17} aria-hidden="true" /><span>Recent history</span></button>}
        </nav>
        <div className="sidebar__bottom">
          <div className="local-storage-card"><div className="local-storage-card__icon"><ShieldCheck size={18} aria-hidden="true" /></div><div><strong>{auth.mode === "local" ? "Private by default" : "Protected workspace"}</strong><span>{auth.mode === "local" ? "Files stay on this device" : "Access is limited to your account"}</span></div><BadgeCheck size={15} className="verified-icon" aria-hidden="true" /></div>
          <button className="side-nav__item side-nav__utility" type="button" onClick={() => setTheme((value) => value === "light" ? "dark" : "light")}><span className="theme-icon">{theme === "light" ? <Moon size={17} aria-hidden="true" /> : <Sun size={17} aria-hidden="true" />}</span><span>Switch to {theme === "light" ? "dark" : "light"} mode</span></button>
          {auth.mode === "hosted" && <button className="side-nav__item side-nav__utility" type="button" onClick={() => void handleLogout()}><LogOut size={17} aria-hidden="true" /><span>Sign out {auth.username ? `· ${auth.username}` : ""}</span></button>}
          <div className="sidebar__footer">DataTwin <span>·</span> v0.1.0</div>
        </div>
      </aside>

      <main className="main-content" id="top">
        <header className="topbar">
          <div className="breadcrumb"><span>Workspace</span><ChevronRight size={14} aria-hidden="true" /><strong>Data comparison</strong></div>
          <div className="topbar__right">{(datasetA || datasetB || job) && <button className="button button--quiet button--small new-comparison-button" type="button" onClick={resetComparison} disabled={comparisonBusy}>New comparison</button>}<div className={`mode-chip ${auth.mode === "local" ? "mode-chip--local" : "mode-chip--hosted"}`}><span />{auth.mode === "local" ? "Local mode" : "Hosted mode"}</div><div className="topbar__divider" /><span className="user-label">{auth.mode === "local" ? "Single-user workspace" : auth.username}</span><button className="icon-button topbar-theme" type="button" onClick={() => setTheme((value) => value === "light" ? "dark" : "light")} aria-label={`Switch to ${theme === "light" ? "dark" : "light"} mode`}>{theme === "light" ? <Moon size={17} aria-hidden="true" /> : <Sun size={17} aria-hidden="true" />}</button></div>
        </header>

        <div className="content-wrap">
          <section className="hero" id="workbench">
            <div className="hero__copy"><div className="hero__badge"><span className="hero__badge-dot" /> PRIVATE DATA WORKSPACE</div><h1>Compare two versions <span>with confidence.</span></h1><p>Follow the guided steps to map fields, check record keys, review changes, and export a report. Your source files stay in this DataTwin workspace.</p></div>
            <div className="hero__illustration" aria-hidden="true"><div className="hero-dataset hero-dataset--a"><span>Previous</span><i /><i /><i /></div><ArrowDownUp size={22} /><div className="hero-dataset hero-dataset--b"><span>Updated</span><i /><i /><i /></div></div>
          </section>

          <nav className="workflow-steps" aria-label="Comparison steps">
            <button className={`workflow-step ${workflowStep === 1 ? "workflow-step--active" : filesReady ? "workflow-step--complete" : ""}`} type="button" onClick={() => scrollToSection("upload-heading")} aria-current={workflowStep === 1 ? "step" : undefined}><span className="workflow-step__number">{filesReady ? <Check size={15} aria-hidden="true" /> : "01"}</span><span><strong>Choose files</strong><small>{filesReady ? "Two datasets ready" : "Upload or select two datasets"}</small></span></button>
            <span className="workflow-steps__connector" aria-hidden="true" />
            <button className={`workflow-step ${workflowStep === 2 ? "workflow-step--active" : workflowStep > 2 ? "workflow-step--complete" : ""}`} type="button" onClick={() => scrollToSection(filesReady ? "setup-heading" : "upload-heading")} aria-current={workflowStep === 2 ? "step" : undefined}><span className="workflow-step__number">{workflowStep > 2 ? <Check size={15} aria-hidden="true" /> : "02"}</span><span><strong>Map and check</strong><small>{!filesReady ? "Waiting for both files" : hasMatchingKey ? "Choose a key and run preflight" : "Select fields and a record key"}</small></span></button>
            <span className="workflow-steps__connector" aria-hidden="true" />
            <button className={`workflow-step ${workflowStep === 3 ? "workflow-step--active workflow-step--complete" : ""}`} type="button" onClick={() => scrollToSection("results")} disabled={job?.status !== "completed"} aria-current={workflowStep === 3 ? "step" : undefined}><span className="workflow-step__number">{workflowStep === 3 ? <Check size={15} aria-hidden="true" /> : "03"}</span><span><strong>Review and export</strong><small>{job?.status === "completed" ? "Results are ready" : "Available after comparison"}</small></span></button>
          </nav>

          {recentJobs.length > 0 && <section className="history-strip" aria-labelledby="history-heading"><div className="history-strip__heading"><div><span className="eyebrow">WORKSPACE HISTORY</span><h2 id="history-heading">Recent comparisons</h2></div><span className="muted">Open a saved result while it remains in retention.</span></div><div className="history-strip__items">{recentJobs.slice(0, 5).map((item) => <button className={`history-item ${job?.id === item.id ? "history-item--active" : ""}`} key={item.id} type="button" onClick={() => { void api.job(item.id).then(setJob).catch((error) => setResultsError(error instanceof Error ? error.message : "This comparison could not be opened.")); }}><span className={`history-item__status history-item__status--${item.status}`} /><span className="history-item__details"><strong>{item.status === "completed" ? "Completed comparison" : item.status.replaceAll("_", " ")}</strong><small>{new Date(item.created_at).toLocaleString()} · {item.id.slice(0, 8)}</small></span><span className="history-item__count">{item.summary?.counts.modified ?? "—"} changed</span></button>)}</div></section>}

          <section className="section-block" aria-labelledby="upload-heading">
            <div className="section-heading section-heading--spaced"><div><span className="eyebrow">STEP 01 · CHOOSE YOUR FILES</span><h2 id="upload-heading">Start with two datasets</h2><p className="muted">CSV and XLSX are supported. Your files are stored in your configured DataTwin data directory.</p></div><div className="upload-limit"><LockKeyhole size={14} aria-hidden="true" /> Private upload</div></div>
            <div className="file-grid">
              <Dropzone side="a" dataset={datasetA} datasets={savedDatasets} busy={uploading.a || comparisonBusy} error={uploadErrors.a} onUpload={uploadFile} onRemove={(side) => void removeDataset(side)} onSelect={(dataset) => setDatasetA(dataset)} />
              <div className="file-grid__connector" aria-hidden="true"><ArrowDownUp size={17} /></div>
              <Dropzone side="b" dataset={datasetB} datasets={savedDatasets} busy={uploading.b || comparisonBusy} error={uploadErrors.b} onUpload={uploadFile} onRemove={(side) => void removeDataset(side)} onSelect={(dataset) => setDatasetB(dataset)} />
            </div>
            {datasetA && datasetB && <div className="dataset-pair-summary"><span className="dataset-pair-summary__icon"><FileSpreadsheet size={16} aria-hidden="true" /></span><span><strong>{datasetA.filename}</strong> ({formatBytes(datasetA.size_bytes)})</span><ArrowRight size={15} aria-hidden="true" /><span className="dataset-pair-summary__icon"><FileSpreadsheet size={16} aria-hidden="true" /></span><span><strong>{datasetB.filename}</strong> ({formatBytes(datasetB.size_bytes)})</span><span className="dataset-pair-summary__hash">SHA-256 fingerprints recorded</span></div>}
          </section>

          {datasetA && datasetB && config ? (
            <ComparisonSetup
              datasetA={datasetA}
              datasetB={datasetB}
              config={config}
              profiles={profiles}
              preflight={preflight}
              busy={preflightBusy || comparisonBusy || profileBusy}
              onConfig={updateConfig}
              onPreflight={() => void runPreflight()}
              onCompare={() => void startComparison()}
              onSaveProfile={(name) => void saveProfile(name)}
              onLoadProfile={(profile) => { setConfig(profile.config); setPreflight(null); }}
            />
          ) : (
            <section className="setup-next-step"><div className="setup-next-step__icon"><ArrowDownUp size={19} aria-hidden="true" /></div><div><strong>Next: set your matching rules</strong><span>Upload both datasets to map equivalent columns and choose a unique key.</span></div><span className="step-lock">STEP 02</span></section>
          )}

          {startingComparison && !job && <section className="job-panel job-panel--queued" role="status" aria-live="polite"><div className="job-panel__icon"><span className="spinner spinner--light" /></div><div className="job-panel__body"><div className="job-panel__title"><strong>Starting your comparison</strong></div><p>Saving the configuration and placing the job in the local queue…</p></div></section>}

          {job && (
            <section className={`job-panel job-panel--${job.status}`} aria-live="polite" aria-label="Comparison status">
              <div className="job-panel__icon">{job.status === "completed" ? <Check size={19} aria-hidden="true" /> : job.status === "failed" || job.status === "interrupted" ? <X size={19} aria-hidden="true" /> : <span className="spinner spinner--light" />}</div>
              <div className="job-panel__body"><div className="job-panel__title"><strong>{job.status === "completed" ? "Comparison complete" : job.status === "failed" ? "Comparison could not finish" : job.status === "cancelled" ? "Comparison cancelled" : "Comparing your datasets"}</strong><span className="job-id">Job {job.id.slice(0, 8)}</span></div><p>{job.error?.message ?? stageLabel(job.stage)}</p>{job.status === "running" && job.progress != null && <div className="progress-track" role="progressbar" aria-label="Comparison progress" aria-valuenow={Math.round(job.progress * 100)} aria-valuemin={0} aria-valuemax={100}><span style={{ width: `${Math.round(job.progress * 100)}%` }} /></div>}</div>
              {(job.status === "queued" || job.status === "running") && <button className="button button--danger-quiet" type="button" onClick={() => void cancelJob()}>Cancel run</button>}
              {job.status === "completed" && <div className="job-panel__complete"><FileCheck2 size={17} aria-hidden="true" /> {((counts.modified ?? 0) + (counts.added ?? 0) + (counts.removed ?? 0) + (counts.ambiguous ?? 0)).toLocaleString()} records need attention</div>}
            </section>
          )}

          {resultsError && <div className="global-error" role="alert"><X size={17} aria-hidden="true" /><span>{resultsError}</span><button className="icon-button" type="button" aria-label="Dismiss error" onClick={() => setResultsError(null)}><X size={16} aria-hidden="true" /></button></div>}

          {job?.status === "completed" && job.summary && (
            <section className="results-section" id="results" aria-labelledby="results-heading">
              <div className="section-heading section-heading--spaced results-heading"><div><span className="eyebrow">STEP 03 · REVIEW THE DIFFERENCE</span><h2 id="results-heading">Your comparison, at a glance</h2><p className="muted">Field-level details remain paged. Open a record to review values and add a reconciliation decision.</p></div><div className="report-action"><label className="sr-only" htmlFor="export-format">Report format</label><select id="export-format" value={exportFormat} onChange={(event) => { setExportFormat(event.target.value as "csv" | "json" | "html"); setDownloadUrl(null); setExportMessage(null); }}><option value="html">HTML report</option><option value="csv">CSV details</option><option value="json">JSON data</option></select><button className="button button--secondary" type="button" onClick={() => void exportReport()} disabled={exportBusy}><Download size={16} aria-hidden="true" />{exportBusy ? "Preparing…" : "Export report"}</button></div></div>
              {exportMessage && <div className={`export-status ${downloadUrl ? "export-status--ready" : ""}`} role="status"><span>{exportBusy && <span className="spinner spinner--small" />}{exportMessage}</span>{downloadUrl && <a href={downloadUrl}><Download size={14} aria-hidden="true" /> Download</a>}</div>}

              <div className="summary-cards" role="list" aria-label="Comparison totals">
                <SummaryCard label="Modified" value={counts.modified ?? 0} tone="amber" icon={<ArrowDownUp size={17} aria-hidden="true" />} detail="Matched records with changes" />
                <SummaryCard label="Added" value={counts.added ?? 0} tone="green" icon={<Upload size={17} aria-hidden="true" />} detail="Only in the updated file" />
                <SummaryCard label="Removed" value={counts.removed ?? 0} tone="red" icon={<X size={17} aria-hidden="true" />} detail="Only in the previous file" />
                <SummaryCard label="Unchanged" value={counts.unchanged ?? 0} tone="blue" icon={<Check size={17} aria-hidden="true" />} detail="Matched with no changes" />
                <SummaryCard label="Needs review" value={incompleteRows} tone="purple" icon={<BellRing size={17} aria-hidden="true" />} detail="Null or duplicate keys" />
                <SummaryCard label="Duplicate groups" value={counts.duplicate_groups ?? 0} tone="slate" icon={<FileWarningIcon />} detail="Repeated rows and keys" />
              </div>

              {(job.summary.schema_differences.only_a as string[] | undefined)?.length || (job.summary.schema_differences.only_b as string[] | undefined)?.length || (job.summary.schema_differences.incompatible_types as unknown[] | undefined)?.length ? (
                <details className="schema-diff-callout"><summary><FileWarningIcon /> Schema differences were found</summary><div><p>DataTwin compares mapped common columns and records missing or incompatible fields in the configuration snapshot.</p><SchemaDifference summary={job.summary.schema_differences} /></div></details>
              ) : null}

              <div className="result-tabs-wrap"><div className="result-tabs" role="tablist" aria-label="Filter comparison results">{resultCategories.map((item) => <button className={`result-tab ${category === item.id ? "result-tab--active" : ""}`} type="button" role="tab" aria-selected={category === item.id} aria-label={`${item.label}: ${item.count.toLocaleString()}. ${item.description}`} key={item.id} onClick={() => chooseCategory(item.id)}><span>{item.label}</span><strong>{item.count.toLocaleString()}</strong></button>)}</div><div className="result-tab-hint"><span className="dot dot--attention" /> Select a category to inspect its records</div></div>
              {category === "duplicates" ? (
                <DuplicatesPanel groups={duplicateGroups} total={resultsTotal} loading={resultsLoading} canNext={Boolean(nextCursor)} canPrevious={cursorStack.length > 1} onNext={nextPage} onPrevious={previousPage} />
              ) : (
                <ResultsTable records={records} total={resultsTotal} loading={resultsLoading} category={category} canPrevious={cursorStack.length > 1} canNext={Boolean(nextCursor)} onPrevious={previousPage} onNext={nextPage} onOpen={(record) => void openRecord(record)} onRefresh={() => setRefreshVersion((value) => value + 1)} />
              )}

              <div className="run-footnote"><div className="run-footnote__item"><Clock3 size={15} aria-hidden="true" /><span>Completed {job.finished_at ? new Date(job.finished_at).toLocaleString() : "just now"}</span></div><div className="run-footnote__item"><ShieldCheck size={15} aria-hidden="true" /><span>Source files were not modified</span></div><div className="run-footnote__item"><FileText size={15} aria-hidden="true" /><span>Configuration snapshot saved with this job</span></div><div className="run-footnote__timings">{Object.entries(job.summary.timings_seconds).map(([key, value]) => `${key.replaceAll("_", " ")}: ${Number(value).toFixed(2)}s`).join(" · ")}</div></div>
            </section>
          )}
          <footer className="page-footer"><span>DataTwin · Local-first comparison and reconciliation</span><span>Files remain in your configured storage until retention cleanup.</span></footer>
        </div>
      </main>

      {selectedRecord && job && <RecordDrawer record={selectedRecord} onClose={() => setSelectedRecord(null)} onDecide={saveDecision} saving={drawerBusy} />}
    </div>
  );
}

function SummaryCard({ label, value, tone, icon, detail }: { label: string; value: number; tone: string; icon: React.ReactNode; detail: string }) {
  return <article className={`summary-card summary-card--${tone}`} role="listitem"><div className="summary-card__top"><span>{label}</span><span className="summary-card__icon">{icon}</span></div><strong className="summary-card__value">{value.toLocaleString()}</strong><span className="summary-card__detail">{detail}</span></article>;
}

function FileWarningIcon() {
  return <CircleHelp size={17} aria-hidden="true" />;
}

function SchemaDifference({ summary }: { summary: Record<string, unknown> }) {
  const onlyA = (summary.only_a as string[] | undefined) ?? [];
  const onlyB = (summary.only_b as string[] | undefined) ?? [];
  const incompatible = (summary.incompatible_types as { a: string; b: string; type_a: string; type_b: string }[] | undefined) ?? [];
  const mapped = (summary.mapped as { a: string; b: string }[] | undefined) ?? [];
  return <ul className="schema-diff-list">{onlyA.map((name) => <li key={`a-${name}`}>Only in A: <strong>{name}</strong></li>)}{onlyB.map((name) => <li key={`b-${name}`}>Only in B: <strong>{name}</strong></li>)}{mapped.map((pair) => <li key={`map-${pair.a}`}>Mapped: <strong>{pair.a}</strong> to <strong>{pair.b}</strong></li>)}{incompatible.map((pair) => <li key={`type-${pair.a}`}>Inferred type differs: <strong>{pair.a}</strong> ({pair.type_a} → {pair.type_b})</li>)}</ul>;
}

