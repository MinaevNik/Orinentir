export type Role = "admin" | "manager" | "employee";

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: Role | string;
  department: string;
  is_active?: boolean;
  created_at?: string;
}

export interface DemoAccount {
  role: string;
  role_label: string;
  email: string;
  password: string;
  full_name: string;
  description: string;
}

export interface Department {
  code: string;
  label: string;
}

export interface Meta {
  app_name: string;
  version: string;
  demo_mode: boolean;
  demo_accounts: DemoAccount[];
  departments: Department[];
  roles: Record<string, string>;
  max_upload_mb: number;
  embedding_dim: number;
  rag_top_k: number;
  llm_model: string;
  embed_model: string;
}

export interface ModelHealth {
  configured: string;
  available: boolean;
}

export interface Health {
  status: "ok" | "degraded";
  version: string;
  database: boolean;
  ollama: boolean;
  llm_model: ModelHealth;
  embed_model: ModelHealth;
  detail: string | null;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  user: User;
}

export interface AclEntry {
  subject_type: string;
  subject_value: string;
}

export interface DocumentOut {
  id: string;
  title: string;
  original_filename: string;
  file_ext: string;
  mime_type: string;
  size_bytes: number;
  description: string | null;
  visibility: "public" | "restricted" | string;
  owner_id: string;
  owner_name: string;
  status: "uploaded" | "processing" | "ready" | "failed" | string;
  error_message: string | null;
  page_count: number | null;
  chunk_count: number;
  embedding_model: string | null;
  processed_at: string | null;
  created_at: string;
  updated_at: string;
  acl: AclEntry[];
  can_manage: boolean;
}

export interface ChunkOut {
  id: string;
  chunk_index: number;
  page_number: number | null;
  section_title: string | null;
  content: string;
  char_count: number;
}

export interface SearchResult {
  chunk_id: string;
  document_id: string;
  document_title: string;
  file_ext: string;
  page_number: number | null;
  section_title: string | null;
  snippet: string;
  score: number;
  semantic_score: number;
  keyword_score: number;
  match_type: string;
}

export interface SearchResponse {
  query: string;
  mode: string;
  results: SearchResult[];
  total: number;
  latency_ms: number;
  query_id: string | null;
}

export interface Source {
  index: number;
  chunk_id: string;
  document_id: string;
  document_title: string;
  file_ext: string;
  page_number: number | null;
  section_title: string | null;
  snippet: string;
  score: number;
  semantic_score: number;
  keyword_score: number;
  cited: boolean;
}

export interface AskResponse {
  conversation_id: string;
  message_id: string | null;
  query_id: string | null;
  answer: string;
  sources: Source[];
  model: string | null;
  latency_ms: number;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  status: "success" | "no_context" | "error" | string;
  created_at: string;
}

export interface MessageOut {
  id: string;
  role: "user" | "assistant" | string;
  content: string;
  sources: Source[];
  model: string | null;
  query_log_id: string | null;
  created_at: string;
  feedback: number | null;
  feedback_comment: string | null;
}

export interface ConversationOut {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  message_count: number;
}

export interface ConversationDetail extends ConversationOut {
  messages: MessageOut[];
}

export interface FeedbackOut {
  id: string;
  message_id: string;
  rating: number;
  comment: string | null;
  created_at: string;
  updated_at: string;
}

export interface FeedbackAdminOut {
  id: string;
  rating: number;
  comment: string | null;
  created_at: string;
  user: {
    id: string;
    full_name: string;
    email: string;
    role: string;
    department: string;
  } | null;
  question: string | null;
  answer_excerpt: string | null;
}

export interface QueryLogOut {
  id: string;
  user: {
    id: string;
    full_name: string;
    email: string;
    role: string;
    department: string;
  } | null;
  conversation_id: string | null;
  message_id: string | null;
  kind: string;
  client: string;
  question: string;
  answer: string | null;
  model: string | null;
  sources: Source[];
  latency_ms: number;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  top_score: number | null;
  status: string;
  error: string | null;
  created_at: string;
}

export interface QueryLogPage {
  items: QueryLogOut[];
  total: number;
  limit: number;
  offset: number;
}

export interface Overview {
  documents_total: number;
  documents_ready: number;
  documents_processing: number;
  documents_failed: number;
  chunks_total: number;
  users_total: number;
  users_active: number;
  queries_total: number;
  rag_queries: number;
  search_queries: number;
  error_queries: number;
  no_context_queries: number;
  avg_latency_ms: number | null;
  feedback_up: number;
  feedback_down: number;
  satisfaction_rate: number | null;
  evaluations_count: number;
  avg_groundedness: number | null;
  avg_relevance: number | null;
  avg_completeness: number | null;
  avg_citation_quality: number | null;
  avg_overall: number | null;
  retrieval_hit_rate: number | null;
  runs_count: number;
  last_run_at: string | null;
}

export interface EvaluationOut {
  id: string;
  run_id: string | null;
  query_log_id: string | null;
  question: string;
  expected_answer: string | null;
  answer: string;
  sources: Source[];
  scores: Record<string, number | string | null>;
  rationale: string | null;
  retrieval_hit: boolean | null;
  judge_model: string;
  latency_ms: number;
  created_at: string;
}

export interface EvaluationRunOut {
  id: string;
  status: "running" | "completed" | "failed" | string;
  judge_model: string;
  total_items: number;
  completed_items: number;
  metrics: Record<string, number | string | null>;
  error: string | null;
  created_at: string;
  finished_at: string | null;
  creator: {
    id: string;
    full_name: string;
    email: string;
    role: string;
    department: string;
  } | null;
}

export interface EvaluationRunDetail extends EvaluationRunOut {
  evaluations: EvaluationOut[];
}

export interface GoldenQuestion {
  id: string;
  question: string;
  expected_answer: string;
  expected_document: string;
  category: string;
}
