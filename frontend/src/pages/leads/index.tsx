import { useCallback, useEffect, useRef, useState } from "react";
import {
  AIPromptPreview,
  CallResult,
  Campaign,
  CampaignCreate,
  CampaignDashboardStats,
  ExcelInspectResponse,
  Lead,
  leadCallingService,
  LeadUploadSummary,
  QueueItem,
  ScheduledFollowUp,
} from "@/services/leadCallingService";

const STATUS_STYLES: Record<string, string> = {
  "Not Called": "bg-slate-100 text-slate-600",
  Calling: "bg-blue-100 text-blue-700",
  Connected: "bg-cyan-100 text-cyan-700",
  "No Answer": "bg-amber-100 text-amber-700",
  Busy: "bg-amber-100 text-amber-700",
  Failed: "bg-red-100 text-red-700",
  Interested: "bg-green-100 text-green-700",
  "Not Interested": "bg-red-100 text-red-700",
  "Follow-up": "bg-purple-100 text-purple-700",
  Appointment: "bg-indigo-100 text-indigo-700",
  Converted: "bg-emerald-100 text-emerald-800",
  "Calling Completed – No Response": "bg-orange-100 text-orange-800",
  "DND / Opted Out": "bg-rose-100 text-rose-800",
};

const QUEUE_STATE_STYLES: Record<string, string> = {
  READY: "bg-emerald-100 text-emerald-700",
  RETRY_SCHEDULED: "bg-amber-100 text-amber-700",
  FOLLOW_UP_SCHEDULED: "bg-purple-100 text-purple-700",
  CALLING: "bg-blue-100 text-blue-700",
  COMPLETED: "bg-slate-100 text-slate-600",
  NO_RESPONSE: "bg-orange-100 text-orange-700",
  DND: "bg-rose-100 text-rose-700",
};

const CANONICAL_FIELDS = [
  { value: "", label: "— Ignore Column —" },
  { value: "name", label: "Name (Required)" },
  { value: "mobile", label: "Mobile (Required)" },
  { value: "email", label: "Email" },
  { value: "company", label: "Company" },
  { value: "city", label: "City" },
  { value: "service", label: "Service" },
  { value: "budget", label: "Budget" },
  { value: "remarks", label: "Remarks" },
  { value: "is_dnd", label: "DND / Opt-Out" },
];

function StatusBadge({ status }: { status: string }) {
  const style = STATUS_STYLES[status] || "bg-slate-100 text-slate-600";
  return (
    <span className={`px-2 py-1 rounded-full text-xs font-medium whitespace-nowrap ${style}`}>
      {status}
    </span>
  );
}

function formatDuration(seconds: number): string {
  const m = Math.floor(seconds / 60).toString().padStart(2, "0");
  const s = Math.floor(seconds % 60).toString().padStart(2, "0");
  return `${m}:${s}`;
}

export default function LeadsDashboardPage() {
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [selectedCampaignId, setSelectedCampaignId] = useState<string>("");
  const [stats, setStats] = useState<CampaignDashboardStats | null>(null);
  const [leads, setLeads] = useState<Lead[]>([]);
  const [results, setResults] = useState<CallResult[]>([]);
  const [queue, setQueue] = useState<QueueItem[]>([]);
  const [followups, setFollowups] = useState<ScheduledFollowUp[]>([]);

  const [activeTab, setActiveTab] = useState<"results" | "queue" | "followups">("results");
  const [statusFilter, setStatusFilter] = useState<string>("");

  const [uploading, setUploading] = useState(false);
  const [runningQueue, setRunningQueue] = useState(false);
  const [uploadSummary, setUploadSummary] = useState<LeadUploadSummary | null>(null);
  const [bannerMessage, setBannerMessage] = useState<string | null>(null);
  const [callingIds, setCallingIds] = useState<Set<string>>(new Set());

  // Column Mapping Modal state
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  const [inspectData, setInspectData] = useState<ExcelInspectResponse | null>(null);
  const [columnMapping, setColumnMapping] = useState<Record<string, string>>({});

  // Prompt & Summary Modals
  const [promptPreview, setPromptPreview] = useState<AIPromptPreview | null>(null);
  const [selectedSummary, setSelectedSummary] = useState<CallResult | null>(null);

  // New Campaign Modal
  const [showCampaignModal, setShowCampaignModal] = useState(false);
  const [campaignForm, setCampaignForm] = useState<CampaignCreate>({
    name: "",
    start_time: "09:00",
    end_time: "19:00",
    calls_per_hour: 30,
    max_attempts: 3,
    retry_delay_minutes: 60,
    delay_between_calls_seconds: 10,
    ai_agent_script: "",
  });

  const fileInputRef = useRef<HTMLInputElement>(null);
  const campaignParam = selectedCampaignId || undefined;

  const refresh = useCallback(async () => {
    const [campRows, dash, leadRows, resultRows, queueRows, fuRows] = await Promise.all([
      leadCallingService.listCampaigns(),
      leadCallingService.getDashboardStats(campaignParam),
      leadCallingService.listLeads(campaignParam),
      leadCallingService.listResults(undefined, campaignParam),
      leadCallingService.getQueue(campaignParam),
      leadCallingService.listFollowups(campaignParam),
    ]);
    setCampaigns(campRows);
    setStats(dash);
    setLeads(leadRows);
    setResults(resultRows);
    setQueue(queueRows);
    setFollowups(fuRows);
  }, [campaignParam]);

  useEffect(() => {
    refresh().catch((err) => {
      console.error(err);
      setBannerMessage(
        "Cannot reach the AI backend at http://localhost:8000. Start it with: cd ai && .venv/bin/uvicorn main:app --reload --port 8000"
      );
    });
    const interval = setInterval(() => refresh().catch(() => {}), 5000);
    return () => clearInterval(interval);
  }, [refresh]);

  const handleFileSelected = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setBannerMessage(null);
    try {
      const inspected = await leadCallingService.inspectExcel(file);
      setPendingFile(file);
      setInspectData(inspected);
      setColumnMapping(inspected.suggested_mapping);
    } catch (err) {
      setBannerMessage(err instanceof Error ? err.message : "Failed to inspect file");
    } finally {
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const handleConfirmUpload = async () => {
    if (!pendingFile) return;
    setUploading(true);
    setBannerMessage(null);
    try {
      const summary = await leadCallingService.uploadLeads(
        pendingFile,
        campaignParam,
        columnMapping
      );
      setUploadSummary(summary);
      setPendingFile(null);
      setInspectData(null);
      await refresh();
    } catch (err) {
      setBannerMessage(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  };

  const handleCall = async (leadId: string) => {
    setCallingIds((prev) => new Set(prev).add(leadId));
    setBannerMessage(null);
    try {
      await leadCallingService.startCall(leadId);
      await refresh();
    } catch (err) {
      setBannerMessage(err instanceof Error ? err.message : "Call failed");
    } finally {
      setCallingIds((prev) => {
        const next = new Set(prev);
        next.delete(leadId);
        return next;
      });
    }
  };

  const handleRunQueue = async () => {
    setRunningQueue(true);
    setBannerMessage(null);
    try {
      const res = await leadCallingService.runQueue(campaignParam, 5, true);
      setBannerMessage(
        res.skipped_reason
          ? res.skipped_reason
          : res.processed === 0
            ? "No pending leads in the calling queue — upload an Excel sheet first."
            : `Queue processed ${res.processed} call(s) automatically.`
      );
      await refresh();
    } catch (err) {
      setBannerMessage(err instanceof Error ? err.message : "Queue run failed");
    } finally {
      setRunningQueue(false);
    }
  };

  const handleToggleDnd = async (lead: Lead) => {
    try {
      await leadCallingService.toggleDnd(lead.id, !lead.is_dnd);
      await refresh();
    } catch (err) {
      setBannerMessage(err instanceof Error ? err.message : "Failed to update DND");
    }
  };

  const handleOpenPrompt = async (leadId: string) => {
    try {
      const prompt = await leadCallingService.getPrompt(leadId);
      setPromptPreview(prompt);
    } catch (err) {
      setBannerMessage(err instanceof Error ? err.message : "Failed to load prompt");
    }
  };

  const handleCreateCampaign = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!campaignForm.name.trim()) return;
    try {
      const created = await leadCallingService.createCampaign(campaignForm);
      setShowCampaignModal(false);
      setSelectedCampaignId(created.id);
      setCampaignForm({
        name: "",
        start_time: "09:00",
        end_time: "19:00",
        calls_per_hour: 30,
        max_attempts: 3,
        retry_delay_minutes: 60,
        delay_between_calls_seconds: 10,
        ai_agent_script: "",
      });
      await refresh();
    } catch (err) {
      setBannerMessage(err instanceof Error ? err.message : "Failed to create campaign");
    }
  };

  const pendingQueueCount = queue.filter(
    (q) => q.queue_state === "READY" || q.queue_state.includes("SCHEDULED")
  ).length;
  const resultByLeadId = new Map(results.map((r) => [r.lead_id, r]));
  const filteredLeads = statusFilter
    ? leads.filter((l) => (resultByLeadId.get(l.id)?.call_status || l.call_status) === statusFilter)
    : leads;

  return (
    <main className="min-h-screen bg-slate-50 p-6 md:p-8">
      <div className="max-w-7xl mx-auto space-y-6">
        {/* Header */}
        <header className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold text-slate-900">
              AI Call Automation from Excel
            </h1>
            <p className="text-slate-500 text-sm mt-1">
              Upload Excel leads, validate & deduplicate, run AI voice campaigns, and export qualified results.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <select
              value={selectedCampaignId}
              onChange={(e) => setSelectedCampaignId(e.target.value)}
              className="text-sm border border-slate-300 bg-white rounded-lg px-3 py-2 text-slate-700"
            >
              <option value="">All Campaigns</option>
              {campaigns.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} ({c.start_time}–{c.end_time})
                </option>
              ))}
            </select>

            <button
              onClick={() => setShowCampaignModal(true)}
              className="border border-slate-300 bg-white text-slate-700 text-sm font-medium px-3.5 py-2 rounded-lg hover:bg-slate-100 transition"
            >
              + Campaign
            </button>

            <label className="cursor-pointer inline-flex items-center gap-2 bg-slate-900 text-white text-sm font-medium px-4 py-2 rounded-lg hover:bg-slate-800 transition">
              {uploading ? "Uploading…" : "Upload Excel"}
              <input
                ref={fileInputRef}
                type="file"
                accept=".xlsx,.xlsm,.xls,.csv"
                className="hidden"
                onChange={handleFileSelected}
                disabled={uploading}
              />
            </label>

            <button
              onClick={handleRunQueue}
              disabled={runningQueue}
              title="Run up to 5 pending calls from the queue"
              className="bg-indigo-600 text-white text-sm font-medium px-4 py-2 rounded-lg hover:bg-indigo-700 disabled:opacity-50 transition"
            >
              {runningQueue ? "Running…" : `Run Queue (${pendingQueueCount})`}
            </button>

            <a
              href={leadCallingService.exportResultsUrl(campaignParam)}
              className="inline-flex items-center gap-2 border border-slate-300 bg-white text-slate-700 text-sm font-medium px-3.5 py-2 rounded-lg hover:bg-slate-100 transition"
            >
              Export .xlsx
            </a>
          </div>
        </header>

        {/* Banner */}
        {bannerMessage && (
          <div className="text-sm text-slate-700 bg-white border border-slate-200 rounded-lg px-4 py-2.5 flex justify-between items-center">
            <span>{bannerMessage}</span>
            <button onClick={() => setBannerMessage(null)} className="text-slate-400 hover:text-slate-600 text-xs">
              Dismiss
            </button>
          </div>
        )}

        {/* Upload Validation Summary */}
        {uploadSummary && (
          <div className="bg-white border border-slate-200 rounded-xl p-4 space-y-2">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-800">Upload Validation Report</h2>
              <button onClick={() => setUploadSummary(null)} className="text-xs text-slate-400 hover:text-slate-600">
                Close
              </button>
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-6 gap-3 text-center">
              <div className="bg-slate-50 rounded-lg p-2">
                <div className="text-lg font-semibold text-slate-900">{uploadSummary.total_rows}</div>
                <div className="text-xs text-slate-500">Total Records</div>
              </div>
              <div className="bg-emerald-50 rounded-lg p-2">
                <div className="text-lg font-semibold text-emerald-700">{uploadSummary.imported}</div>
                <div className="text-xs text-emerald-600">Ready to Call</div>
              </div>
              <div className="bg-blue-50 rounded-lg p-2">
                <div className="text-lg font-semibold text-blue-700">{uploadSummary.valid_numbers}</div>
                <div className="text-xs text-blue-600">Valid Numbers</div>
              </div>
              <div className="bg-red-50 rounded-lg p-2">
                <div className="text-lg font-semibold text-red-700">{uploadSummary.invalid_numbers}</div>
                <div className="text-xs text-red-600">Invalid Numbers</div>
              </div>
              <div className="bg-amber-50 rounded-lg p-2">
                <div className="text-lg font-semibold text-amber-700">{uploadSummary.duplicates}</div>
                <div className="text-xs text-amber-600">Duplicates</div>
              </div>
              <div className="bg-rose-50 rounded-lg p-2">
                <div className="text-lg font-semibold text-rose-700">{uploadSummary.dnd_skipped}</div>
                <div className="text-xs text-rose-600">DND / Opt-Out</div>
              </div>
            </div>
            {uploadSummary.errors.length > 0 && (
              <details className="text-xs text-slate-500 pt-1">
                <summary className="cursor-pointer hover:text-slate-700">
                  View {uploadSummary.errors.length} validation warning(s)
                </summary>
                <ul className="mt-1 list-disc pl-5 space-y-0.5 max-h-32 overflow-y-auto">
                  {uploadSummary.errors.map((err, i) => (
                    <li key={i}>{err}</li>
                  ))}
                </ul>
              </details>
            )}
          </div>
        )}

        {/* KPI Cards */}
        {stats && (
          <section className="grid grid-cols-3 sm:grid-cols-5 lg:grid-cols-9 gap-3">
            {[
              { label: "Total Leads", value: stats.total_leads, tone: "text-slate-900" },
              { label: "Valid Leads", value: stats.valid_leads, tone: "text-slate-900" },
              { label: "Calls Done", value: stats.calls_completed, tone: "text-blue-700" },
              { label: "Connected", value: stats.connected, tone: "text-cyan-700" },
              { label: "No Answer", value: stats.no_answer, tone: "text-amber-700" },
              { label: "Failed", value: stats.failed, tone: "text-red-700" },
              { label: "Hot Leads", value: stats.hot_leads, tone: "text-green-700" },
              { label: "Appointments", value: stats.appointments, tone: "text-indigo-700" },
              { label: "Converted", value: stats.converted, tone: "text-emerald-700" },
            ].map((kpi) => (
              <div key={kpi.label} className="bg-white border border-slate-200 rounded-xl p-3">
                <div className="text-xs text-slate-500">{kpi.label}</div>
                <div className={`text-xl font-semibold mt-1 ${kpi.tone}`}>{kpi.value}</div>
              </div>
            ))}
          </section>
        )}

        {/* Tabs */}
        <div className="flex items-center justify-between border-b border-slate-200">
          <div className="flex gap-6">
            {[
              { id: "results", label: `Leads & Results (${leads.length})` },
              { id: "queue", label: `Calling Queue (${queue.filter((q) => q.queue_state === "READY" || q.queue_state.includes("SCHEDULED")).length} pending)` },
              { id: "followups", label: `Follow-ups & Retries (${followups.filter((f) => f.status === "pending").length} due)` },
            ].map((tab) => (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id as "results" | "queue" | "followups")}
                className={`pb-3 text-sm font-medium border-b-2 transition ${
                  activeTab === tab.id
                    ? "border-slate-900 text-slate-900"
                    : "border-transparent text-slate-500 hover:text-slate-700"
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>

          {activeTab === "results" && (
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="mb-2 text-xs border border-slate-300 bg-white rounded-lg px-2.5 py-1.5 text-slate-700"
            >
              <option value="">All Statuses</option>
              {Object.keys(STATUS_STYLES).map((st) => (
                <option key={st} value={st}>
                  {st}
                </option>
              ))}
            </select>
          )}
        </div>

        {/* Tab 1: Leads & Results */}
        {activeTab === "results" && (
          <div className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-slate-500 text-left">
                <tr>
                  <th className="px-4 py-3 font-medium">Lead</th>
                  <th className="px-4 py-3 font-medium">Mobile</th>
                  <th className="px-4 py-3 font-medium">Service</th>
                  <th className="px-4 py-3 font-medium">Call Status</th>
                  <th className="px-4 py-3 font-medium">Attempts</th>
                  <th className="px-4 py-3 font-medium">Duration</th>
                  <th className="px-4 py-3 font-medium">Interest</th>
                  <th className="px-4 py-3 font-medium">Score</th>
                  <th className="px-4 py-3 font-medium">Next Action</th>
                  <th className="px-4 py-3 font-medium text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filteredLeads.length === 0 && (
                  <tr>
                    <td colSpan={10} className="px-4 py-10 text-center text-slate-400">
                      No leads found — upload an Excel sheet to get started.
                    </td>
                  </tr>
                )}
                {filteredLeads.map((lead) => {
                  const result = resultByLeadId.get(lead.id);
                  const isCalling =
                    callingIds.has(lead.id) || result?.call_status === "Calling";
                  return (
                    <tr key={lead.id} className="hover:bg-slate-50">
                      <td className="px-4 py-3">
                        <div className="font-medium text-slate-900">{lead.name}</div>
                        {(lead.company || lead.city) && (
                          <div className="text-xs text-slate-400">
                            {[lead.company, lead.city].filter(Boolean).join(" • ")}
                          </div>
                        )}
                      </td>
                      <td className="px-4 py-3 text-slate-600">{lead.mobile}</td>
                      <td className="px-4 py-3 text-slate-600">{lead.service || "—"}</td>
                      <td className="px-4 py-3">
                        <StatusBadge status={result?.call_status || lead.call_status} />
                      </td>
                      <td className="px-4 py-3 text-slate-600">{lead.attempt_count}</td>
                      <td className="px-4 py-3 text-slate-600">
                        {result ? formatDuration(result.duration_seconds) : "00:00"}
                      </td>
                      <td className="px-4 py-3 text-slate-600">{result?.interest ?? "—"}</td>
                      <td className="px-4 py-3 text-slate-600">{result?.score ?? "—"}</td>
                      <td className="px-4 py-3 text-slate-600 max-w-[200px] truncate" title={result?.next_action}>
                        {result?.next_action ?? "Call Lead"}
                      </td>
                      <td className="px-4 py-3 text-right whitespace-nowrap space-x-1.5">
                        <button
                          onClick={() => handleOpenPrompt(lead.id)}
                          className="text-xs font-medium px-2.5 py-1 rounded-md border border-slate-200 text-slate-600 hover:bg-slate-100"
                        >
                          Prompt
                        </button>
                        {result?.ai_summary && (
                          <button
                            onClick={() => setSelectedSummary(result)}
                            className="text-xs font-medium px-2.5 py-1 rounded-md border border-indigo-200 text-indigo-700 hover:bg-indigo-50"
                          >
                            Summary
                          </button>
                        )}
                        <button
                          onClick={() => handleToggleDnd(lead)}
                          className={`text-xs font-medium px-2.5 py-1 rounded-md border ${
                            lead.is_dnd
                              ? "border-rose-300 bg-rose-50 text-rose-700"
                              : "border-slate-200 text-slate-500 hover:bg-slate-100"
                          }`}
                        >
                          {lead.is_dnd ? "DND" : "Opt-out"}
                        </button>
                        <button
                          onClick={() => handleCall(lead.id)}
                          disabled={isCalling || lead.is_dnd}
                          className="text-xs font-medium px-3 py-1 rounded-md bg-slate-900 text-white hover:bg-slate-800 disabled:opacity-40 disabled:cursor-not-allowed"
                        >
                          {isCalling ? "Calling…" : "Call Now"}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        {/* Tab 2: Calling Queue */}
        {activeTab === "queue" && (
          <div className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-slate-500 text-left">
                <tr>
                  <th className="px-4 py-3 font-medium">#</th>
                  <th className="px-4 py-3 font-medium">Lead</th>
                  <th className="px-4 py-3 font-medium">Mobile</th>
                  <th className="px-4 py-3 font-medium">Service</th>
                  <th className="px-4 py-3 font-medium">Queue State</th>
                  <th className="px-4 py-3 font-medium">Attempts</th>
                  <th className="px-4 py-3 font-medium">Next Scheduled Call</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {queue.map((item, idx) => (
                  <tr key={item.lead_id} className="hover:bg-slate-50">
                    <td className="px-4 py-3 text-slate-400">{idx + 1}</td>
                    <td className="px-4 py-3 font-medium text-slate-900">{item.name}</td>
                    <td className="px-4 py-3 text-slate-600">{item.mobile}</td>
                    <td className="px-4 py-3 text-slate-600">{item.service || "—"}</td>
                    <td className="px-4 py-3">
                      <span
                        className={`px-2 py-1 rounded-full text-xs font-medium ${
                          QUEUE_STATE_STYLES[item.queue_state] || "bg-slate-100 text-slate-600"
                        }`}
                      >
                        {item.queue_state}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-slate-600">
                      {item.attempt_count} / {item.max_attempts}
                    </td>
                    <td className="px-4 py-3 text-slate-600">
                      {item.next_call_at ? new Date(item.next_call_at).toLocaleString() : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Tab 3: Scheduled Follow-ups */}
        {activeTab === "followups" && (
          <div className="bg-white border border-slate-200 rounded-xl overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-slate-500 text-left">
                <tr>
                  <th className="px-4 py-3 font-medium">Lead</th>
                  <th className="px-4 py-3 font-medium">Mobile</th>
                  <th className="px-4 py-3 font-medium">Type</th>
                  <th className="px-4 py-3 font-medium">Scheduled For</th>
                  <th className="px-4 py-3 font-medium">Reason</th>
                  <th className="px-4 py-3 font-medium">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {followups.length === 0 && (
                  <tr>
                    <td colSpan={6} className="px-4 py-10 text-center text-slate-400">
                      No follow-ups or retries scheduled yet.
                    </td>
                  </tr>
                )}
                {followups.map((fu) => (
                  <tr key={fu.id} className="hover:bg-slate-50">
                    <td className="px-4 py-3 font-medium text-slate-900">{fu.lead_name}</td>
                    <td className="px-4 py-3 text-slate-600">{fu.mobile}</td>
                    <td className="px-4 py-3 uppercase text-xs font-medium text-slate-600">
                      {fu.kind.replace("_", " ")}
                    </td>
                    <td className="px-4 py-3 text-slate-700">
                      {new Date(fu.scheduled_for).toLocaleString()}
                    </td>
                    <td className="px-4 py-3 text-slate-600">{fu.reason}</td>
                    <td className="px-4 py-3">
                      <span className="px-2 py-0.5 rounded-full text-xs bg-slate-100 text-slate-700">
                        {fu.status}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Column Mapping Modal */}
      {inspectData && pendingFile && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50">
          <div className="bg-white rounded-xl max-w-2xl w-full p-6 space-y-4 max-h-[90vh] overflow-y-auto">
            <div className="flex justify-between items-center">
              <h2 className="text-lg font-semibold text-slate-900">
                Map Excel Columns ({inspectData.total_rows} rows detected)
              </h2>
              <button
                onClick={() => {
                  setInspectData(null);
                  setPendingFile(null);
                }}
                className="text-slate-400 hover:text-slate-600 text-sm"
              >
                Cancel
              </button>
            </div>
            <div className="space-y-2">
              {inspectData.headers.map((header) => (
                <div key={header} className="flex items-center justify-between gap-4 text-sm">
                  <span className="font-medium text-slate-700 w-1/2 truncate">{header}</span>
                  <select
                    value={columnMapping[header] || ""}
                    onChange={(e) =>
                      setColumnMapping((prev) => ({ ...prev, [header]: e.target.value }))
                    }
                    className="w-1/2 border border-slate-300 rounded-lg px-2.5 py-1.5 text-slate-700"
                  >
                    {CANONICAL_FIELDS.map((f) => (
                      <option key={f.value} value={f.value}>
                        {f.label}
                      </option>
                    ))}
                  </select>
                </div>
              ))}
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => {
                  setInspectData(null);
                  setPendingFile(null);
                }}
                className="px-4 py-2 text-sm border border-slate-300 rounded-lg text-slate-700"
              >
                Cancel
              </button>
              <button
                onClick={handleConfirmUpload}
                disabled={uploading}
                className="px-4 py-2 text-sm bg-slate-900 text-white rounded-lg hover:bg-slate-800 disabled:opacity-50"
              >
                {uploading ? "Importing…" : "Validate & Import Leads"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* AI Prompt Preview Modal */}
      {promptPreview && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50">
          <div className="bg-white rounded-xl max-w-xl w-full p-6 space-y-4 max-h-[90vh] overflow-y-auto">
            <div className="flex justify-between items-center">
              <h2 className="text-lg font-semibold text-slate-900">AI Voice Agent Prompt</h2>
              <button onClick={() => setPromptPreview(null)} className="text-sm text-slate-400">
                Close
              </button>
            </div>
            <div className="space-y-3 text-sm">
              <div>
                <div className="text-xs font-semibold uppercase text-slate-400">Opening Line</div>
                <p className="mt-1 p-3 bg-indigo-50 text-indigo-950 rounded-lg">
                  {promptPreview.opening_line}
                </p>
              </div>
              <div>
                <div className="text-xs font-semibold uppercase text-slate-400">System Prompt</div>
                <p className="mt-1 p-3 bg-slate-50 text-slate-700 rounded-lg">
                  {promptPreview.system_prompt}
                </p>
              </div>
              <div>
                <div className="text-xs font-semibold uppercase text-slate-400">
                  Qualifying Questions
                </div>
                <ul className="mt-1 list-disc pl-5 space-y-1 text-slate-700">
                  {promptPreview.key_questions.map((q, i) => (
                    <li key={i}>{q}</li>
                  ))}
                </ul>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* AI Call Summary Modal */}
      {selectedSummary && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50">
          <div className="bg-white rounded-xl max-w-xl w-full p-6 space-y-4 max-h-[90vh] overflow-y-auto">
            <div className="flex justify-between items-center">
              <h2 className="text-lg font-semibold text-slate-900">
                Call Summary — {selectedSummary.name}
              </h2>
              <button onClick={() => setSelectedSummary(null)} className="text-sm text-slate-400">
                Close
              </button>
            </div>
            <div className="grid grid-cols-2 gap-3 text-sm">
              <div className="bg-slate-50 p-3 rounded-lg">
                <div className="text-xs text-slate-400">Interest / Score</div>
                <div className="font-semibold text-slate-900">
                  {selectedSummary.interest} ({selectedSummary.score ?? "—"}/100)
                </div>
              </div>
              <div className="bg-slate-50 p-3 rounded-lg">
                <div className="text-xs text-slate-400">Extracted Budget</div>
                <div className="font-semibold text-slate-900">
                  {selectedSummary.extracted_budget || "—"}
                </div>
              </div>
              <div className="bg-slate-50 p-3 rounded-lg">
                <div className="text-xs text-slate-400">Requirement</div>
                <div className="font-semibold text-slate-900">
                  {selectedSummary.requirement || "—"}
                </div>
              </div>
              <div className="bg-slate-50 p-3 rounded-lg">
                <div className="text-xs text-slate-400">Timeline</div>
                <div className="font-semibold text-slate-900">
                  {selectedSummary.timeline || "—"}
                </div>
              </div>
            </div>
            <div className="text-sm space-y-2">
              <div>
                <div className="text-xs font-semibold uppercase text-slate-400">AI Summary</div>
                <p className="mt-1 text-slate-700">{selectedSummary.ai_summary}</p>
              </div>
              <div>
                <div className="text-xs font-semibold uppercase text-slate-400">Next Action</div>
                <p className="mt-1 text-slate-700">{selectedSummary.next_action}</p>
              </div>
              {selectedSummary.recording_ref && (
                <div>
                  <div className="text-xs font-semibold uppercase text-slate-400">
                    Recording Reference
                  </div>
                  <p className="mt-1 text-xs font-mono text-slate-500">
                    {selectedSummary.recording_ref}
                  </p>
                </div>
              )}
              {selectedSummary.transcript && (
                <div>
                  <div className="text-xs font-semibold uppercase text-slate-400">Transcript</div>
                  <pre className="mt-1 p-3 bg-slate-50 rounded-lg text-xs text-slate-700 whitespace-pre-wrap">
                    {selectedSummary.transcript}
                  </pre>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* New Campaign Modal */}
      {showCampaignModal && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50">
          <form
            onSubmit={handleCreateCampaign}
            className="bg-white rounded-xl max-w-lg w-full p-6 space-y-4"
          >
            <h2 className="text-lg font-semibold text-slate-900">Create Calling Campaign</h2>
            <div className="space-y-3 text-sm">
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">Campaign Name</label>
                <input
                  required
                  value={campaignForm.name}
                  onChange={(e) => setCampaignForm({ ...campaignForm, name: e.target.value })}
                  placeholder="August Website Leads"
                  className="w-full border border-slate-300 rounded-lg px-3 py-2"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-slate-600 mb-1">Start Time</label>
                  <input
                    type="time"
                    value={campaignForm.start_time}
                    onChange={(e) => setCampaignForm({ ...campaignForm, start_time: e.target.value })}
                    className="w-full border border-slate-300 rounded-lg px-3 py-2"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-600 mb-1">End Time</label>
                  <input
                    type="time"
                    value={campaignForm.end_time}
                    onChange={(e) => setCampaignForm({ ...campaignForm, end_time: e.target.value })}
                    className="w-full border border-slate-300 rounded-lg px-3 py-2"
                  />
                </div>
              </div>
              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="block text-xs font-medium text-slate-600 mb-1">Calls / hr</label>
                  <input
                    type="number"
                    min={1}
                    value={campaignForm.calls_per_hour}
                    onChange={(e) =>
                      setCampaignForm({ ...campaignForm, calls_per_hour: Number(e.target.value) })
                    }
                    className="w-full border border-slate-300 rounded-lg px-3 py-2"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-600 mb-1">Max Attempts</label>
                  <input
                    type="number"
                    min={1}
                    max={10}
                    value={campaignForm.max_attempts}
                    onChange={(e) =>
                      setCampaignForm({ ...campaignForm, max_attempts: Number(e.target.value) })
                    }
                    className="w-full border border-slate-300 rounded-lg px-3 py-2"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-600 mb-1">Retry (min)</label>
                  <input
                    type="number"
                    min={1}
                    value={campaignForm.retry_delay_minutes}
                    onChange={(e) =>
                      setCampaignForm({
                        ...campaignForm,
                        retry_delay_minutes: Number(e.target.value),
                      })
                    }
                    className="w-full border border-slate-300 rounded-lg px-3 py-2"
                  />
                </div>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">
                  Custom AI Agent Script / Instructions
                </label>
                <textarea
                  rows={3}
                  value={campaignForm.ai_agent_script}
                  onChange={(e) =>
                    setCampaignForm({ ...campaignForm, ai_agent_script: e.target.value })
                  }
                  placeholder="Optional: Mention 15% festive discount for bookings this week..."
                  className="w-full border border-slate-300 rounded-lg px-3 py-2"
                />
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowCampaignModal(false)}
                className="px-4 py-2 text-sm border border-slate-300 rounded-lg text-slate-700"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="px-4 py-2 text-sm bg-slate-900 text-white rounded-lg hover:bg-slate-800"
              >
                Create Campaign
              </button>
            </div>
          </form>
        </div>
      )}
    </main>
  );
}
