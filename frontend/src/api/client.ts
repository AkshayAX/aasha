// Thin typed client for the gateway. All services live behind /api on the same origin.

export type Lang = string; // language code from the registry (en, kn, hi, ta, ...)

export interface User {
  id: string;
  phone: string;
  real_name: string;
  nickname: string;
  reputation: number;
  preferred_language: Lang;
  created_at: string;
  role?: "citizen" | "admin";
}

export type RegionLevel = "country" | "state" | "district" | "authority" | "city" | "ward";
export interface RegionRef { code: string; level: RegionLevel; name: string }
export interface RegionChild extends RegionRef {
  open: number;
  resolved: number;
  median_days_to_resolve: number | null;
  oldest_open_days: number | null;
}
export type RegionChildKind = "states" | "districts" | "cities" | "wards";

export interface RegionPage extends RegionRef {
  state_code: string | null;
  breadcrumbs: RegionRef[];
  office: { name: string; website: string | null; helpline: string | null } | null;
  totals: { issues: number; open: number; resolved: number; open_high_severity: number; reports: number;
    reopened: number; open_over_30_days: number; resolution_rate: number | null; median_days_to_resolve: number | null };
  by_category: { id: string; name: string; open: number; resolved: number }[];
  months: { month: string; reported: number; resolved: number }[];
  oldest_open: { id: string; code: string; title: string; category_id: string; severity: string; reporters_count: number;
    address: string | null; created_at: string; days_open: number }[];
  /** First page of each child list; more via Api.regionChildren(code, kind, next_cursor). */
  children: Partial<Record<RegionChildKind, Page<RegionChild>>>;
}

export interface OtpSent {
  provider: "sns" | "test" | "mock" | "log";
  masked_phone: string;
  expires_in: number;
  resend_after: number;
  demo_code: string | null;
}

export interface LeaderRow { rank: number; nickname: string; points: number; level: string | null; level_number: number | null }

export interface BadgeProgress {
  id: string;
  name: string;
  description: string;
  unit: string;
  tier: number;
  tier_name: "bronze" | "silver" | "gold" | null;
  awarded_at: string | null;
  count: number;
  next_at: number | null;
  thresholds: number[];
}

export interface Rewards {
  nickname: string;
  points: number;
  level: { level: number; name: string; floor: number; next: { name: string; at: number; remaining: number } | null };
  badges: BadgeProgress[];
  history?: { points: number; rule: string; label: string; issue_code: string | null; issue_id: string | null;
    note: string | null; earned_at: string }[];
  rules?: { id: string; points: number; label: string }[];
  daily_cap?: number;
}

export interface FileSpec {
  kind: "contacts" | "routing";
  title: string;
  description: string;
  key: string;
  fields: { name: string; required: boolean; description: string; allowed: string[]; example: string }[];
  template: string;
}

export interface UploadResult {
  errors: string[];
  summary: Record<string, number>;
  changes: { key: string; title?: string; office?: string; fields: Record<string, [string | null, string | null]> }[];
  applied: boolean;
  dry_run: boolean;
  errors_total?: number;
  changes_total?: number;
}

export interface DigestPreview {
  kind: "daily" | "monthly";
  period: string;
  transport: string;
  held_for_review: Record<string, number>;
  /** every recipient for the period; `mails` is one page of them (most complaints first) */
  totals: { mails: number; issues: number };
  matching: number | null;
  mails: { position_code: string; post: string; holder: string | null; office: string; to: string;
    contact_status: string; issues: number; subject: string }[];
  next_cursor: string | null;
}

export interface MailBox {
  transport: string;
  auto_send: boolean;
  daily_at: string;
  monthly_day: number;
  mails: { id: string; kind: string; period: string; to: string; subject: string; contact_status: string;
    issues: number; status: string; attempts: number; last_error: string | null; created_at: string;
    sent_at: string | null }[];
  mails_next_cursor: string | null;
  runs_next_cursor: string | null;
  runs: { kind: string; period: string; run: number; actor: string; built_at: string; mails: number;
    issues: number; held: Record<string, number> }[];
}

export interface DirectoryImport {
  id: number;
  imported_at: string;
  kind: string;
  mode: string | null;
  actor: string;
  filename: string | null;
  report: Record<string, unknown>;
  has_file: boolean;
}

export interface Area {
  id: number;
  name: string;
  names?: Record<string, string> | null;
  city: string;
  district: string;
  state: string;
  lat: number;
  lng: number;
}

export interface Category {
  id: string;
  name_en: string;
  names: Record<string, string>;
  spoken?: Record<string, string> | null;
  icon: string;
  department: string;
  dedup_radius_m: number;
  dedup_window_days: number;
  deletion_window_hours: number;
}

export interface Ward {
  id: number;
  number: string;
  name: string;
  names?: Record<string, string> | null;
  body: string;
  zone?: string | null;
  district: string;
  state: string;
  lgd_code?: string | null;
}

export interface WardDetail extends Ward {
  current: boolean;
  open: number;
  resolved: number;
  open_high_severity: number;
  median_days_to_resolve: number | null;
  oldest_open_days: number | null;
  boundary_source: string;
}

export interface Responsible {
  status: "routed" | "needs_contact" | "no_directory" | "no_ward";
  department: string | null;
  agency: string | null;
  agency_helpline: string | null;
  note: string | null;
  chain: {
    level: number;
    office: string;
    office_kind: string;
    title: string;
    department: string;
    holder_name: string | null;
    contact_status: "verified" | "unverified" | "demo";
    verified_at: string | null;
    source_url: string | null;
    recipient: boolean;
  }[];
}

export interface Issue {
  id: string;
  code: string;
  category_id: string;
  category_name: string;
  category_icon: string;
  title: string;
  titles?: Record<string, string>;
  description: string;
  severity: "low" | "medium" | "high";
  lat: number;
  lng: number;
  address: string | null;
  area: Area | null;
  ward?: Ward | null;
  photo_url: string | null;
  status: "open" | "resolved" | "withdrawn";
  reporters_count: number;
  resolved_votes: number;
  unresolved_votes: number;
  reopened_count: number;
  created_by_nick: string;
  created_at: string;
  last_reported_at: string;
  resolved_at: string | null;
  distance_m?: number | null;
}

export interface TimelineEvent { type: string; user_nick: string | null; meta: Record<string, unknown> | null; created_at: string }

/** A cursor page: pass next_cursor back as `cursor` for the next page (null = last page). */
export interface Page<T> {
  items: T[];
  next_cursor: string | null;
  total?: number | null;
}

export interface MapView { south: number; west: number; north: number; east: number; zoom: number }
export interface MapCluster { lat: number; lng: number; issues: number; open: number; reporters: number }
export type MapData =
  | { kind: "issues"; in_view: number; truncated: boolean; items: Issue[] }
  | { kind: "clusters"; in_view: number; truncated: boolean; items: MapCluster[] };

export interface IssueDetail extends Issue {
  /** Newest events in time order; older ones via Api.issueEvents(id, timeline_next_cursor). */
  timeline: TimelineEvent[];
  timeline_total: number;
  timeline_next_cursor: string | null;
  me: {
    report_id: string;
    reported_at: string;
    can_withdraw_until: string;
    can_withdraw: boolean;
    my_vote: "resolved" | "unresolved" | null;
    my_vote_at: string | null;
  } | null;
  regions: RegionRef[];
}

export interface Draft {
  category_id: string;
  title: string;
  title_local?: string;
  description: string;
  severity: "low" | "medium" | "high";
  transcript?: string;
  language?: Lang;
  lat: number | null;
  lng: number | null;
  place?: string | null;
  ward?: Ward | null;
  photo_url?: string | null;
}

export interface AgentSession {
  stage: "idle" | "confirm_report" | "choose_issue" | "confirm_vote" | "confirm_action" | "confirm_own";
  conversation_id?: string;
  action_id?: string;
  action?: { kind: string; code?: string; title?: string };
  draft?: Draft;
  pending_vote?: { id: string; title: string; code: string; vote: "resolved" | "unresolved" };
  candidates?: { id: string; title: string; code: string }[];
  vote?: string;
}

export interface TurnResult {
  reply: string;
  language: Lang;
  intent: string;
  engine: string;
  session: AgentSession;
  ui: {
    draft?: Draft;
    issues?: Issue[];
    created?: { merged: boolean; reopened: boolean; already_reported: boolean; issue: Issue; report_id: string };
  };
}

export interface AgentConfig {
  llm: { provider: string; model: string; available: boolean; last_error: string | null };
  /** default "auto" lets the app choose per device; server = the server engine "auto" falls back to. */
  stt: { default: string; options: string[]; server: string | null };
  tts: { default: string; options: string[] };
  languages: { code: string; name: string; native: string; bcp47: string; tier: "full" | "ai" }[];
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

const TOKEN_KEY = "aasha.token";
export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (t: string | null) => (t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY)),
};

function detailToMessage(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => (typeof d === "object" && d && "msg" in d ? String((d as { msg: string }).msg).replace(/^Value error, /, "") : String(d)))
      .join("; ");
  }
  return "Something went wrong";
}

export async function api<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = tokenStore.get();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let body = init.body;
  if (init.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(init.json);
  }
  let res: Response;
  try {
    res = await fetch(path, { ...init, headers, body });
  } catch {
    throw new ApiError(0, "Network error. Check your connection.");
  }
  if (!res.ok) {
    let msg = res.statusText;
    try {
      msg = detailToMessage((await res.json()).detail);
    } catch {
      /* non-JSON error */
    }
    if (res.status === 401 && token) tokenStore.set(null);
    throw new ApiError(res.status, msg);
  }
  const type = res.headers.get("content-type") || "";
  // application/json and structured +json types (e.g. application/geo+json)
  return (/[/+]json\b/.test(type) ? res.json() : res.blob()) as Promise<T>;
}

export const Api = {
  register: (b: { phone: string; real_name: string; nickname: string; preferred_language: Lang }) =>
    api<OtpSent>("/api/users/auth/register", { method: "POST", json: b }),
  login: (phone: string) =>
    api<OtpSent>("/api/users/auth/login", { method: "POST", json: { phone } }),
  verify: (phone: string, code: string) =>
    api<{ access_token: string; user: User }>("/api/users/auth/verify", { method: "POST", json: { phone, code } }),
  authOptions: () => api<{ sms: boolean; demo_numbers: string[]; demo_code: string | null }>("/api/users/auth/options"),
  me: () => api<User>("/api/users/me"),
  regionChildren: (code: string, kind: RegionChildKind, cursor: string) =>
    api<Page<RegionChild>>(`/api/issues/regions/${encodeURIComponent(code)}/children/${kind}?cursor=${encodeURIComponent(cursor)}`),
  region: (code: string, lang: string) => api<RegionPage>(`/api/issues/regions/${encodeURIComponent(code)}?lang=${lang}`),
  regionSearch: (q: string) =>
    api<(RegionRef & { state: string; issues?: number })[]>(`/api/issues/regions/search?q=${encodeURIComponent(q)}`),
  patchMe: (b: Partial<Pick<User, "real_name" | "preferred_language">>) => api<User>("/api/users/me", { method: "PATCH", json: b }),
  leaderboard: (period: "week" | "month" | "all" = "all", state?: string) =>
    api<LeaderRow[]>(`/api/users/leaderboard?period=${period}${state ? `&state=${state}` : ""}&limit=20`),
  myRewards: () => api<Rewards>("/api/users/me/rewards"),
  publicRewards: (nickname: string) => api<Rewards>(`/api/users/profile/${encodeURIComponent(nickname)}/rewards`),

  categories: () => api<Category[]>("/api/issues/categories"),
  issues: (params: Record<string, string | number | boolean | undefined>) => {
    const q = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => v !== undefined && v !== "" && q.set(k, String(v)));
    return api<Page<Issue>>(`/api/issues?${q}`);
  },
  issueEvents: (id: string, cursor: string) =>
    api<Page<TimelineEvent>>(`/api/issues/${id}/events?cursor=${encodeURIComponent(cursor)}&limit=50`),
  issuesMap: (v: MapView, filters: { status: string; category: string }, signal?: AbortSignal) => {
    const q = new URLSearchParams({ min_lat: String(v.south), min_lng: String(v.west), max_lat: String(v.north),
      max_lng: String(v.east), zoom: String(v.zoom), status: filters.status });
    if (filters.category) q.set("category", filters.category);
    return api<MapData>(`/api/issues/map?${q}`, { signal });
  },
  issue: (id: string) => api<IssueDetail>(`/api/issues/${id}`),
  vote: (id: string, vote: "resolved" | "unresolved") =>
    api<{ issue: Issue; status_changed: boolean }>(`/api/issues/${id}/votes`, { method: "POST", json: { vote } }),
  withdraw: (reportId: string) => api<Issue>(`/api/issues/reports/${reportId}`, { method: "DELETE" }),
  createReport: (b: Record<string, unknown>) =>
    api<{ merged: boolean; reopened: boolean; already_reported: boolean; issue: Issue }>("/api/issues/reports", { method: "POST", json: b }),
  responsible: (issueId: string) => api<Responsible>(`/api/issues/${issueId}/responsible`),
  admin: {
    files: () => api<FileSpec[]>("/api/issues/admin/directory/files"),
    /** Every problem and change of a checked file, as a CSV download (nothing is saved). */
    uploadReport: (kind: FileSpec["kind"], file: File, mode: "update" | "replace") => {
      const fd = new FormData();
      fd.append("file", file, file.name);
      return api<Blob>(`/api/issues/admin/directory/files/${kind}/upload?mode=${mode}&dry_run=true&report=true`,
        { method: "POST", body: fd }).then((blob) => {
        const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: `${kind}-check-report.csv` });
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      });
    },
    upload: (kind: FileSpec["kind"], file: File, opts: { mode: "update" | "replace"; dryRun: boolean }) => {
      const fd = new FormData();
      fd.append("file", file, file.name);
      return api<UploadResult>(
        `/api/issues/admin/directory/files/${kind}/upload?mode=${opts.mode}&dry_run=${opts.dryRun}`,
        { method: "POST", body: fd });
    },
    imports: (cursor?: string | null) =>
      api<Page<DirectoryImport>>(`/api/issues/admin/directory/imports${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ""}`),
    digestPreview: (kind: "daily" | "monthly", q = "", cursor: string | null = null) => {
      const p = new URLSearchParams({ kind });
      if (q) p.set("q", q);
      if (cursor) p.set("cursor", cursor);
      return api<DigestPreview>(`/api/issues/admin/digests/preview?${p}`);
    },
    digestHtml: (kind: "daily" | "monthly", positionCode: string) =>
      api<Blob>(`/api/issues/admin/digests/preview/${positionCode}.html?kind=${kind}`).then((b) => b.text()),
    digestRun: (kind: "daily" | "monthly", again: boolean) =>
      api<{ status: string; mails?: number; run?: number }>(
        `/api/issues/admin/digests/run?kind=${kind}&again=${again}`, { method: "POST" }),
    digestSendNow: (kind: "daily" | "monthly", positionCode?: string) =>
      api<{ transport: string; counts: Record<string, number>;
        mails: { to: string; subject: string; status: string; error: string | null }[] }>(
        `/api/issues/admin/digests/send-now?kind=${kind}` +
          (positionCode ? `&position_code=${encodeURIComponent(positionCode)}` : ""), { method: "POST" }),
    outbox: () => api<MailBox>("/api/issues/admin/mail/outbox"),
    outboxMails: (cursor: string) =>
      api<Page<MailBox["mails"][number]>>(`/api/issues/admin/mail/outbox/mails?cursor=${encodeURIComponent(cursor)}`),
    retryMail: (id: string) => api<{ status: string }>(`/api/issues/admin/mail/${id}/retry`, { method: "POST" }),
    coverage: () => api<{ regions: { code: string | null; name: string; bodies: number; ward_offices: number;
      districts: number; posts: number; verified: number; demo: number; oldest_verification: string | null }[];
      last_sync: string | null }>("/api/issues/directory/coverage"),
    /** Authenticated file download (template, export, an import's original file). */
    download: async (path: string, filename: string) => {
      const blob = await api<Blob>(path);
      const url = URL.createObjectURL(blob);
      const a = Object.assign(document.createElement("a"), { href: url, download: filename });
      a.click();
      URL.revokeObjectURL(url);
    },
  },
  upload: (file: Blob) => {
    const fd = new FormData();
    fd.append("file", file, "photo.jpg");
    return api<{ url: string }>("/api/issues/uploads", { method: "POST", body: fd });
  },
  geocode: (lat: number, lng: number) =>
    api<{ area: Area | null; address: string | null; ward: Ward | null }>(`/api/issues/geocode?lat=${lat}&lng=${lng}`),
  /** Ward outlines (GeoJSON, simplified for the zoom level) with open-issue counts. */
  wardsInView: (b: { south: number; west: number; north: number; east: number }, zoom: number) =>
    api<GeoJSON.FeatureCollection>(
      `/api/issues/wards?min_lat=${b.south}&min_lng=${b.west}&max_lat=${b.north}&max_lng=${b.east}&zoom=${zoom}`),
  ward: (id: number) => api<WardDetail>(`/api/issues/wards/${id}`),
  boundarySources: () =>
    api<{ key: string; title: string; version: string; licence: string; attribution: string; source_url: string }[]>(
      "/api/issues/boundaries"),

  agentConfig: () => api<AgentConfig>("/api/agent/config"),
  turn: (b: { text: string; language: Lang; session: AgentSession; location?: { lat: number; lng: number } | null; photo_url?: string | null }) =>
    api<TurnResult>("/api/agent/turn", { method: "POST", json: b }),
  stt: (audio: Blob, language: Lang, provider: string, timeoutMs = 30_000) => {
    const fd = new FormData();
    fd.append("audio", audio, "speech.wav");
    fd.append("language", language);
    fd.append("provider", provider);
    const ctrl = new AbortController();
    const timer = window.setTimeout(() => ctrl.abort(), timeoutMs);
    return api<{ text: string; provider: string }>("/api/agent/stt", { method: "POST", body: fd, signal: ctrl.signal })
      .finally(() => window.clearTimeout(timer));
  },
  tts: (text: string, language: Lang, provider: string) =>
    api<Blob>("/api/agent/tts", { method: "POST", json: { text, language, provider } }),

  filters: () =>
    api<{
      states: { state: string; districts: { district: string; cities: string[] }[] }[];
      categories: { id: string; name_en: string; names: Record<string, string>; icon: string }[];
    }>("/api/analytics/filters"),
  summary: (q: string) => api<Summary>(`/api/analytics/summary?${q}`),
  timeseries: (q: string) => api<{ day: string; reported: number; resolved: number }[]>(`/api/analytics/timeseries?${q}`),
};

export interface Summary {
  totals: {
    issues: number;
    open: number;
    resolved: number;
    reports: number;
    reopened: number;
    avg_resolution_hours: string | number | null;
    open_high_severity: number;
    citizens: number;
    resolution_rate: number;
  };
  by_category: { id: string; name_en: string; names: Record<string, string>; icon: string; open: number; resolved: number; reports: number }[];
  by_region: { state: string; city: string; area: string; area_id: number | null; open: number; resolved: number; reports: number }[];
  by_state: { state: string; open: number; resolved: number }[];
}

// ---------------- funds: donations and the public ledger ----------------
export interface FundsOrg {
  name: string | null;
  registration: string | null;
  tax_deductible: boolean;
  registration_80g: string | null;
  contact_email: string | null;
}

export type PaymentMode = "demo" | "test" | "live";

export interface FundsConfig {
  provider: "demo" | "razorpay";
  mode: PaymentMode;
  webhooks: boolean;
  key_id: string | null;
  currency: string;
  min_rupees: number;
  max_rupees: number;
  presets: number[];
  org: FundsOrg;
}

export interface DonationOrder {
  donation_id: string;
  provider: "demo" | "razorpay";
  key_id: string | null;
  order_id: string;
  amount_paise: number;
  receipt_number: string;
  prefill: { name: string; email: string };
}

export interface DonationReceipt {
  id: string;
  receipt_number: string;
  status: "created" | "paid" | "failed" | "refunded";
  amount: number;
  name: string;
  paid_at: string | null;
  method: string | null;
  failure_reason: string | null;
  org: FundsOrg;
}

export interface LedgerDonation { receipt_number: string; date: string; amount: number; name: string | null }
export interface LedgerSpending {
  id: number; date: string; category: string; description: string; payee: string; amount: number;
  proof_url: string | null; voided: boolean; void_reason: string | null;
}

export interface Ledger {
  totals: { received: number; spent: number; balance: number; donations: number; donors: number; expenses: number };
  months: { month: string; received: number; spent: number; donations: number }[];
  spent_by_category: { category: string; amount: number }[];
  donations: LedgerDonation[];
  donations_next_cursor: string | null;
  spending: LedgerSpending[];
  spending_next_cursor: string | null;
  updated_at: string;
  mode: PaymentMode;
  org: FundsOrg;
}

export const Funds = {
  config: () => api<FundsConfig>("/api/funds/config"),
  donate: (b: { amount_rupees: number; name: string; email: string; show_name: boolean; indian_declaration: boolean }) =>
    api<DonationOrder>("/api/funds/donations", { method: "POST", json: b }),
  checkout: (id: string, b: { payment_id: string; order_id: string; signature: string }) =>
    api<DonationReceipt>(`/api/funds/donations/${id}/checkout`, { method: "POST", json: b }),
  demoPay: (id: string) => api<DonationReceipt>(`/api/funds/donations/${id}/demo-pay`, { method: "POST" }),
  receipt: (id: string) => api<DonationReceipt>(`/api/funds/donations/${id}`),
  ledger: () => api<Ledger>("/api/funds/ledger"),
  ledgerDonations: (cursor: string) =>
    api<Page<LedgerDonation>>(`/api/funds/ledger/donations?cursor=${encodeURIComponent(cursor)}`),
  ledgerSpending: (cursor: string) =>
    api<Page<LedgerSpending>>(`/api/funds/ledger/spending?cursor=${encodeURIComponent(cursor)}`),
  adminDonations: (cursor?: string | null) => api<Page<{ id: string; receipt_number: string; created_at: string; amount: number; status: string;
    name: string; email: string; method: string | null; failure_reason: string | null }>>(
    `/api/funds/admin/donations${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ""}`),
  adminSummary: () => api<{ provider: string; mode: PaymentMode; webhooks: boolean; categories: string[] }>(
    "/api/funds/admin/summary"),
  addSpending: (b: { spent_on: string; category: string; description: string; payee: string; amount_rupees: number;
    proof_url: string | null }) => api<{ id: number }>("/api/funds/admin/spending", { method: "POST", json: b }),
  voidSpending: (id: number, reason: string) =>
    api<{ id: number }>(`/api/funds/admin/spending/${id}/void`, { method: "POST", json: { reason } }),
};

export const inr = (n: number) =>
  `₹${n.toLocaleString("en-IN", { minimumFractionDigits: n % 1 ? 2 : 0, maximumFractionDigits: 2 })}`;

/** Shown on every money page unless real payments are on. */
/** Catalogue keys for the "no real money" banner (see i18n). */
export const PAYMENT_MODE_NOTE = { demo: "modeDemo", test: "modeTest" } as const;
