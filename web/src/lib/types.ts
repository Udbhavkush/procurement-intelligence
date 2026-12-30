export type Option = { code: string; name: string };

export type Options = {
  countries: Option[];
  categories: Option[];
  methods: { method: string; procurement_group: string; tenders: number }[];
  projects: { project_id: string; name: string; country_code: string }[];
};

export type Prediction = {
  status: "ok" | "not_enough_evidence" | "unavailable";
  reason: string | null;
  low_days: number;
  typical_days: number;
  high_days: number;
  range_covers_percent: number;
  typical_error_days: number;
  similar_tenders: number;
  factors: { name: string; effect_percent: number }[];
  assumptions: string[];
};

export type SimilarContract = {
  contract_number: string;
  description: string;
  country: string;
  method: string | null;
  signing_date: string | null;
  project_id: string;
  project_name: string;
  amount_usd: number | null;
  suppliers: string[];
  duration_days: number | null;
};

export type Check = { name: string; result: "ok" | "look" | "info" | "unknown"; message: string };

export type PlanResult = {
  question: string;
  checks: Check[];
  prediction: Prediction;
  similar_contracts: SimilarContract[];
};

export type Opinion = {
  source: string;
  label: string;
  value: string;
  rated_on: string;
  document_id: string | null;
};

export type Conflict = {
  project_id: string;
  project_name: string;
  serious: boolean;
  most_trusted: Opinion;
  opinions: Opinion[];
  summary: string;
};

export type Source = {
  passage_id: number;
  section: string | null;
  page_start: number | null;
  doc_type: string;
  title: string;
  country: string | null;
  published_on: string;
};

export type Answer = {
  status: "ok" | "not_enough_evidence";
  claims: { kind: "risk" | "lesson" | "finding"; text: string; passage_ids: number[] }[];
  sources: Source[];
  conflicts: Conflict[];
  notes: { feedback_id: number; question: string; note: string; reviewed_at: string }[];
  removed_claims: number;
  searched_for: string | null;
};

export type AnswerEvent =
  | { type: "step"; step: string }
  | { type: "answer"; answer: Answer }
  | { type: "error"; message: string };

export type Passage = Source & {
  text: string;
  page_end: number | null;
  pdf_url: string | null;
  url: string | null;
  before: string[];
  after: string[];
};

export type ProjectSummary = {
  project_id: string;
  name: string;
  country_code: string;
  status: string | null;
  approval_date: string | null;
  commitment_usd: number | null;
  contracts: number;
  reports: number;
};

export type Rating = {
  source: string;
  dimension: string;
  rated_on: string;
  value: string;
  document_id: string | null;
};

export type Warning = {
  kind: string;
  serious: boolean;
  title: string;
  explanation: string;
  count: number;
  cases: {
    reference: string;
    description: string | null;
    detail: string;
    plan_date: string;
    pdf_url: string | null;
  }[];
};

export type Monitoring = {
  plan_date: string | null;
  purchases: number;
  statuses: Record<string, number>;
  warnings: Warning[];
};

export type FeedbackItem = {
  feedback_id: number;
  created_at: string;
  question: string;
  country_code: string | null;
  reason: string | null;
  comment: string | null;
  claims: { text: string }[];
};

export type FeedbackPage = {
  waiting: FeedbackItem[];
  totals: { answers: number; helpful: number; approved: number };
};

export type ProjectDetail = {
  project_id: string;
  name: string;
  country: string | null;
  status: string | null;
  approval_date: string | null;
  commitment_usd: number | null;
  implementing_agency: string | null;
  objective: string | null;
  conflict: Conflict | null;
  monitoring: Monitoring;
  ratings: Rating[];
  contracts: (Omit<SimilarContract, "country" | "project_id" | "project_name"> & {
    category: string | null;
  })[];
  contract_totals: { contracts: number; amount_usd: number | null };
  evidence: {
    passage_id: number;
    method: string;
    confidence: number;
    contract: string;
    text: string;
    page_start: number | null;
    title: string;
    doc_type: string;
    contracts: number;
  }[];
  reports: {
    document_id: string;
    doc_type: string;
    title: string;
    published_on: string;
    pdf_url: string | null;
    file_status: string;
  }[];
};

type Scores = { median_error_days: number; mean_error_days: number; coverage: number };

export type Status = {
  counts: Record<
    | "projects"
    | "contracts"
    | "notices"
    | "tenders"
    | "passages"
    | "plans"
    | "planned_purchases"
    | "reports"
    | "missing_reports",
    number
  >;
  tender_matching: { status: string; tenders: number }[];
  steps: {
    step: string;
    status: string;
    started_at: string;
    finished_at: string | null;
    error: string | null;
  }[];
  model: {
    model_version: string;
    evaluation: {
      test_period: [string, string];
      improvement_range: [number, number];
      results: Record<string, { tenders: number; model: Scores; baseline: Scores }>;
      median_error_by_group: Record<string, number>;
    };
  } | null;
};
