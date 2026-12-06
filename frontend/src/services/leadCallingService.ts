// API client for the AI Call Automation from Excel feature (ai-service).
// Configure NEXT_PUBLIC_AI_SERVICE_URL in .env.local; defaults to local dev.

const AI_SERVICE_URL =
  process.env.NEXT_PUBLIC_AI_SERVICE_URL || "http://localhost:8000";

export type CallStatus =
  | "Not Called"
  | "Calling"
  | "Connected"
  | "No Answer"
  | "Busy"
  | "Failed"
  | "Interested"
  | "Not Interested"
  | "Follow-up"
  | "Appointment"
  | "Converted"
  | "Calling Completed – No Response"
  | "DND / Opted Out";

export type CampaignStatus = "Draft" | "Running" | "Paused" | "Completed";

export interface Campaign {
  id: string;
  name: string;
  status: CampaignStatus;
  start_time: string;
  end_time: string;
  calls_per_hour: number;
  max_attempts: number;
  retry_delay_minutes: number;
  delay_between_calls_seconds: number;
  ai_agent_script?: string | null;
  created_at: string;
  updated_at: string;
}

export interface CampaignCreate {
  name: string;
  start_time: string;
  end_time: string;
  calls_per_hour: number;
  max_attempts: number;
  retry_delay_minutes: number;
  delay_between_calls_seconds: number;
  ai_agent_script?: string;
}

export interface Lead {
  id: string;
  campaign_id?: string | null;
  name: string;
  mobile: string;
  email?: string | null;
  company?: string | null;
  city?: string | null;
  service?: string | null;
  budget?: string | null;
  remarks?: string | null;
  is_dnd: boolean;
  call_status: CallStatus;
  attempt_count: number;
  next_call_at?: string | null;
  sales_status?: string | null;
  created_at: string;
}

export interface CallResult {
  id: string;
  lead_id: string;
  campaign_id?: string | null;
  name: string;
  mobile: string;
  call_status: CallStatus;
  duration_seconds: number;
  interest: "High" | "Medium" | "Low" | "—";
  score: number | null;
  next_action: string;
  transcript?: string | null;
  notes?: string | null;
  attempt_number: number;
  call_date?: string | null;
  call_time?: string | null;
  ai_summary?: string | null;
  requirement?: string | null;
  extracted_budget?: string | null;
  timeline?: string | null;
  follow_up_at?: string | null;
  appointment_at?: string | null;
  sales_status?: string | null;
  recording_ref?: string | null;
  updated_at: string;
}

export interface ExcelInspectResponse {
  headers: string[];
  suggested_mapping: Record<string, string>;
  sample_rows: Record<string, string>[];
  total_rows: number;
}

export interface LeadUploadSummary {
  total_rows: number;
  imported: number;
  valid_numbers: number;
  invalid_numbers: number;
  duplicates: number;
  dnd_skipped: number;
  empty_rows: number;
  skipped: number;
  errors: string[];
  leads: Lead[];
}

export interface AIPromptPreview {
  lead_id: string;
  system_prompt: string;
  opening_line: string;
  key_questions: string[];
  context: Record<string, unknown>;
}

export interface QueueItem {
  lead_id: string;
  campaign_id?: string | null;
  name: string;
  mobile: string;
  service?: string | null;
  queue_state: string;
  call_status: CallStatus;
  attempt_count: number;
  max_attempts: number;
  next_call_at?: string | null;
  is_dnd: boolean;
}

export interface ScheduledFollowUp {
  id: string;
  lead_id: string;
  campaign_id?: string | null;
  lead_name: string;
  mobile: string;
  scheduled_for: string;
  reason: string;
  kind: "follow_up" | "retry";
  status: "pending" | "completed" | "cancelled";
  created_at: string;
}

export interface CampaignDashboardStats {
  total_leads: number;
  valid_leads: number;
  calls_completed: number;
  connected: number;
  no_answer: number;
  failed: number;
  hot_leads: number;
  appointments: number;
  converted: number;
  dnd_count: number;
  pending_queue: number;
  scheduled_followups: number;
}

export interface QueueRunResult {
  processed: number;
  called_lead_ids: string[];
  skipped_reason?: string | null;
}

async function handle<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const body = await res.text().catch(() => "");
    throw new Error(`Request failed (${res.status}): ${body}`);
  }
  return res.json();
}

export const leadCallingService = {
  async inspectExcel(file: File): Promise<ExcelInspectResponse> {
    const formData = new FormData();
    formData.append("file", file);
    const res = await fetch(`${AI_SERVICE_URL}/api/v1/leads/inspect`, {
      method: "POST",
      body: formData,
    });
    return handle<ExcelInspectResponse>(res);
  },

  async uploadLeads(
    file: File,
    campaignId?: string,
    columnMapping?: Record<string, string>
  ): Promise<LeadUploadSummary> {
    const formData = new FormData();
    formData.append("file", file);
    if (campaignId) formData.append("campaign_id", campaignId);
    if (columnMapping) {
      formData.append("column_mapping", JSON.stringify(columnMapping));
    }
    const res = await fetch(`${AI_SERVICE_URL}/api/v1/leads/upload`, {
      method: "POST",
      body: formData,
    });
    return handle<LeadUploadSummary>(res);
  },

  async listCampaigns(): Promise<Campaign[]> {
    const res = await fetch(`${AI_SERVICE_URL}/api/v1/leads/campaigns`);
    return handle<Campaign[]>(res);
  },

  async createCampaign(payload: CampaignCreate): Promise<Campaign> {
    const res = await fetch(`${AI_SERVICE_URL}/api/v1/leads/campaigns`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    return handle<Campaign>(res);
  },

  async updateCampaign(
    campaignId: string,
    payload: Partial<Campaign>
  ): Promise<Campaign> {
    const res = await fetch(
      `${AI_SERVICE_URL}/api/v1/leads/campaigns/${campaignId}`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }
    );
    return handle<Campaign>(res);
  },

  async getDashboardStats(campaignId?: string): Promise<CampaignDashboardStats> {
    const q = campaignId ? `?campaign_id=${encodeURIComponent(campaignId)}` : "";
    const res = await fetch(`${AI_SERVICE_URL}/api/v1/leads/dashboard${q}`);
    return handle<CampaignDashboardStats>(res);
  },

  async getQueue(campaignId?: string): Promise<QueueItem[]> {
    const q = campaignId ? `?campaign_id=${encodeURIComponent(campaignId)}` : "";
    const res = await fetch(`${AI_SERVICE_URL}/api/v1/leads/queue${q}`);
    return handle<QueueItem[]>(res);
  },

  async runQueue(
    campaignId?: string,
    batchSize = 5,
    ignoreWindow = true
  ): Promise<QueueRunResult> {
    const params = new URLSearchParams({
      batch_size: String(batchSize),
      ignore_window: String(ignoreWindow),
    });
    if (campaignId) params.set("campaign_id", campaignId);
    const res = await fetch(
      `${AI_SERVICE_URL}/api/v1/leads/queue/run?${params.toString()}`,
      { method: "POST" }
    );
    return handle<QueueRunResult>(res);
  },

  async listFollowups(
    campaignId?: string,
    status?: string
  ): Promise<ScheduledFollowUp[]> {
    const params = new URLSearchParams();
    if (campaignId) params.set("campaign_id", campaignId);
    if (status) params.set("status", status);
    const q = params.toString() ? `?${params.toString()}` : "";
    const res = await fetch(`${AI_SERVICE_URL}/api/v1/leads/followups${q}`);
    return handle<ScheduledFollowUp[]>(res);
  },

  async listLeads(campaignId?: string): Promise<Lead[]> {
    const q = campaignId ? `?campaign_id=${encodeURIComponent(campaignId)}` : "";
    const res = await fetch(`${AI_SERVICE_URL}/api/v1/leads${q}`);
    return handle<Lead[]>(res);
  },

  async getPrompt(leadId: string): Promise<AIPromptPreview> {
    const res = await fetch(
      `${AI_SERVICE_URL}/api/v1/leads/${leadId}/prompt`
    );
    return handle<AIPromptPreview>(res);
  },

  async startCall(leadId: string): Promise<CallResult> {
    const res = await fetch(`${AI_SERVICE_URL}/api/v1/leads/${leadId}/call`, {
      method: "POST",
    });
    return handle<CallResult>(res);
  },

  async toggleDnd(leadId: string, dnd: boolean): Promise<Lead> {
    const res = await fetch(
      `${AI_SERVICE_URL}/api/v1/leads/${leadId}/dnd?dnd=${dnd}`,
      { method: "POST" }
    );
    return handle<Lead>(res);
  },

  async listResults(
    status?: CallStatus,
    campaignId?: string
  ): Promise<CallResult[]> {
    const params = new URLSearchParams();
    if (status) params.set("status", status);
    if (campaignId) params.set("campaign_id", campaignId);
    const query = params.toString() ? `?${params.toString()}` : "";
    const res = await fetch(`${AI_SERVICE_URL}/api/v1/leads/results${query}`);
    return handle<CallResult[]>(res);
  },

  exportResultsUrl(campaignId?: string): string {
    const q = campaignId ? `?campaign_id=${encodeURIComponent(campaignId)}` : "";
    return `${AI_SERVICE_URL}/api/v1/leads/results/export${q}`;
  },
};
