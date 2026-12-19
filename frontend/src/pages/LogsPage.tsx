import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import {
  ChevronLeft,
  ChevronRight,
  Download,
  FileClock,
  FilterX,
  ScrollText,
  Search,
  Sparkles,
  X,
} from "lucide-react";
import { apiDownload, apiGet, apiPost, formatApiError } from "../api";
import type { EvaluationOut, QueryLogOut, QueryLogPage, User } from "../types";
import {
  clientLabel,
  formatDate,
  formatNumber,
  formatShortDate,
  kindLabel,
  queryStatusLabel,
  renderRichText,
  roleLabel,
  stripMarkdown,
} from "../utils";
import { Badge, EmptyState, ErrorBanner, Modal, PageLoader, Spinner, useToast } from "../ui";

const PAGE_SIZE = 25;

function statusTone(status: string): "success" | "warning" | "danger" {
  if (status === "success") return "success";
  if (status === "no_context") return "warning";
  return "danger";
}

function ScoreRow({ label, value }: { label: string; value: number | null | undefined }) {
  if (value === null || value === undefined) return null;
  const tone = value >= 4 ? "good" : value >= 3 ? "mid" : "bad";
  return (
    <span className={`score-pill ${tone}`}>
      {label}: <b>{formatNumber(value, 1)}</b>
    </span>
  );
}

export default function LogsPage() {
  const toast = useToast();
  const [data, setData] = useState<QueryLogPage | null>(null);
  const [users, setUsers] = useState<User[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [query, setQuery] = useState("");
  const [appliedQuery, setAppliedQuery] = useState("");
  const [kind, setKind] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [userId, setUserId] = useState("");
  const [offset, setOffset] = useState(0);

  const [selected, setSelected] = useState<QueryLogOut | null>(null);
  const [evaluation, setEvaluation] = useState<EvaluationOut | null>(null);
  const [evaluating, setEvaluating] = useState(false);
  const [exporting, setExporting] = useState(false);
  const requestSeq = useRef(0);

  const queryString = useMemo(() => {
    const params = new URLSearchParams();
    if (appliedQuery.trim()) params.set("q", appliedQuery.trim());
    if (kind) params.set("kind", kind);
    if (statusFilter) params.set("status", statusFilter);
    if (userId) params.set("user_id", userId);
    return params;
  }, [appliedQuery, kind, statusFilter, userId]);

  const loadLogs = useCallback(async () => {
    const seq = ++requestSeq.current;
    setLoading(true);
    try {
      const params = new URLSearchParams(queryString);
      params.set("limit", String(PAGE_SIZE));
      params.set("offset", String(offset));
      const result = await apiGet<QueryLogPage>(`/api/admin/logs?${params.toString()}`);
      if (seq !== requestSeq.current) return;
      setData(result);
      setError(null);
    } catch (err) {
      if (seq === requestSeq.current) setError(formatApiError(err));
    } finally {
      if (seq === requestSeq.current) setLoading(false);
    }
  }, [offset, queryString]);

  useEffect(() => {
    void loadLogs();
  }, [loadLogs]);

  useEffect(() => {
    apiGet<User[]>("/api/admin/users")
      .then(setUsers)
      .catch(() => undefined);
  }, []);

  const submitSearch = (event: FormEvent) => {
    event.preventDefault();
    setOffset(0);
    setAppliedQuery(query);
  };

  const resetFilters = () => {
    setQuery("");
    setAppliedQuery("");
    setKind("");
    setStatusFilter("");
    setUserId("");
    setOffset(0);
  };

  const hasFilters = Boolean(query || appliedQuery || kind || statusFilter || userId);

  const exportCsv = async () => {
    setExporting(true);
    try {
      const params = new URLSearchParams(queryString);
      const suffix = params.toString() ? `?${params.toString()}` : "";
      await apiDownload(`/api/admin/logs/export.csv${suffix}`, "query_logs.csv");
      toast.success("Журнал экспортирован в CSV");
    } catch (err) {
      toast.error(formatApiError(err));
    } finally {
      setExporting(false);
    }
  };

  const openLog = (log: QueryLogOut) => {
    setSelected(log);
    setEvaluation(null);
  };

  const evaluateLog = async (log: QueryLogOut) => {
    setEvaluating(true);
    try {
      const result = await apiPost<EvaluationOut>(`/api/admin/evaluations/answers/${log.id}`);
      setEvaluation(result);
      toast.success("Ответ оценён локальной моделью-судьёй");
    } catch (err) {
      toast.error(formatApiError(err));
    } finally {
      setEvaluating(false);
    }
  };

  const total = data?.total ?? 0;
  const currentPage = Math.floor(offset / PAGE_SIZE) + 1;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>Журнал запросов</h1>
          <p>
            Все обращения к ассистенту и поиску: кто спрашивал, что ответила модель, какие источники использованы,
            задержка и статус. Данные доступны администраторам и выгружаются в CSV.
          </p>
        </div>
        <div className="page-actions">
          <button type="button" className="btn btn-secondary" onClick={() => void loadLogs()} disabled={loading}>
            <ScrollText size={15} /> Обновить
          </button>
          <button type="button" className="btn btn-primary" onClick={() => void exportCsv()} disabled={exporting || total === 0}>
            {exporting ? <Spinner size={15} /> : <Download size={15} />} Экспорт CSV
          </button>
        </div>
      </div>

      <form className="filters" onSubmit={submitSearch}>
        <div className="field grow">
          <label htmlFor="logs-q">Поиск по вопросу и ответу</label>
          <input
            id="logs-q"
            className="input"
            placeholder="Например: командировка, отпуск, пропуск…"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            maxLength={200}
          />
        </div>
        <div className="field">
          <label htmlFor="logs-kind">Тип запроса</label>
          <select
            id="logs-kind"
            className="select"
            value={kind}
            onChange={(event) => {
              setKind(event.target.value);
              setOffset(0);
            }}
          >
            <option value="">Все типы</option>
            <option value="rag">RAG-чат</option>
            <option value="search">Поиск</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor="logs-status">Статус</label>
          <select
            id="logs-status"
            className="select"
            value={statusFilter}
            onChange={(event) => {
              setStatusFilter(event.target.value);
              setOffset(0);
            }}
          >
            <option value="">Все статусы</option>
            <option value="success">Успешно</option>
            <option value="no_context">Нет контекста</option>
            <option value="error">Ошибка</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor="logs-user">Сотрудник</label>
          <select
            id="logs-user"
            className="select"
            value={userId}
            onChange={(event) => {
              setUserId(event.target.value);
              setOffset(0);
            }}
          >
            <option value="">Все сотрудники</option>
            {users.map((item) => (
              <option key={item.id} value={item.id}>
                {item.full_name}
              </option>
            ))}
          </select>
        </div>
        <button type="submit" className="btn btn-primary">
          <Search size={15} /> Найти
        </button>
        {hasFilters && (
          <button type="button" className="btn btn-ghost" onClick={resetFilters}>
            <FilterX size={15} /> Сбросить
          </button>
        )}
      </form>

      {error && <ErrorBanner message={error} onRetry={() => void loadLogs()} />}

      {loading && !data ? (
        <PageLoader label="Загружаем журнал запросов…" />
      ) : !data || data.items.length === 0 ? (
        <div className="card">
          <EmptyState
            icon={<FileClock size={26} />}
            title={hasFilters ? "По фильтрам ничего не найдено" : "Журнал пока пуст"}
            text={
              hasFilters
                ? "Попробуйте изменить условия поиска или сбросить фильтры."
                : "Задайте вопрос ассистенту или выполните поиск — каждая операция появится в журнале с источниками и метриками."
            }
            action={
              hasFilters ? (
                <button type="button" className="btn btn-secondary" onClick={resetFilters}>
                  <FilterX size={15} /> Сбросить фильтры
                </button>
              ) : undefined
            }
          />
        </div>
      ) : (
        <>
          <div className="table-wrap" style={{ opacity: loading ? 0.6 : 1, transition: "opacity 0.15s" }}>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Время</th>
                  <th>Сотрудник</th>
                  <th>Тип</th>
                  <th style={{ minWidth: 280 }}>Вопрос и ответ</th>
                  <th>Статус</th>
                  <th>Задержка</th>
                  <th>Лучший результат</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((log) => (
                  <tr key={log.id} className="clickable" onClick={() => openLog(log)}>
                    <td className="nowrap">
                      <div className="cell-main" style={{ fontWeight: 600 }}>
                        {formatShortDate(log.created_at)}
                      </div>
                      <div className="cell-sub">{formatDate(log.created_at)}</div>
                    </td>
                    <td>
                      <div className="cell-main">{log.user?.full_name ?? "Система"}</div>
                      <div className="cell-sub">
                        {log.user ? `${roleLabel(log.user.role)} · ${log.user.department}` : "—"}
                      </div>
                    </td>
                    <td>
                      <Badge tone={log.kind === "rag" ? "brand" : "teal"}>{kindLabel(log.kind)}</Badge>
                      <div className="cell-sub" style={{ marginTop: 4 }}>
                        {clientLabel(log.client)}
                      </div>
                    </td>
                    <td>
                      <div className="cell-main">{log.question}</div>
                      {log.answer ? (
                        <div className="answer-preview" style={{ marginTop: 3 }}>
                          {stripMarkdown(log.answer)}
                        </div>
                      ) : (
                        <div className="cell-sub">{log.error ?? "Ответ не сформирован"}</div>
                      )}
                    </td>
                    <td>
                      <Badge tone={statusTone(log.status)} dot>
                        {queryStatusLabel(log.status)}
                      </Badge>
                    </td>
                    <td className="nowrap">
                      <span className="mono">{log.latency_ms} мс</span>
                      {(log.prompt_tokens !== null || log.completion_tokens !== null) && (
                        <div className="cell-sub">
                          {log.prompt_tokens ?? 0} → {log.completion_tokens ?? 0} ток.
                        </div>
                      )}
                    </td>
                    <td className="nowrap">
                      {log.top_score === null || log.top_score === undefined ? (
                        <span className="muted">—</span>
                      ) : (
                        <span className="mono">{Math.round(log.top_score * 100)}%</span>
                      )}
                      <div className="cell-sub">источников: {log.sources.length}</div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="pagination">
            <span>
              Показано {offset + 1}–{Math.min(offset + data.items.length, total)} из {total} записей
            </span>
            <div className="pagination-actions">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={offset === 0 || loading}
                onClick={() => setOffset((value) => Math.max(0, value - PAGE_SIZE))}
              >
                <ChevronLeft size={15} /> Назад
              </button>
              <span className="hint" style={{ alignSelf: "center" }}>
                Стр. {currentPage} из {totalPages}
              </span>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={offset + PAGE_SIZE >= total || loading}
                onClick={() => setOffset((value) => value + PAGE_SIZE)}
              >
                Вперёд <ChevronRight size={15} />
              </button>
            </div>
          </div>
        </>
      )}

      {selected && (
        <Modal
          title="Детали запроса"
          subtitle={`${formatDate(selected.created_at)} · ${kindLabel(selected.kind)} · ${clientLabel(selected.client)}`}
          width={760}
          onClose={() => setSelected(null)}
          footer={
            <>
              <button type="button" className="btn btn-ghost" onClick={() => setSelected(null)}>
                <X size={15} /> Закрыть
              </button>
              {selected.answer ? (
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => void evaluateLog(selected)}
                  disabled={evaluating}
                >
                  {evaluating ? <Spinner size={15} /> : <Sparkles size={15} />}
                  {evaluating ? "Судья оценивает…" : evaluation ? "Оценить повторно" : "Оценить ответ LLM-судьёй"}
                </button>
              ) : null}
            </>
          }
        >
          <div className="log-detail-grid">
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
              <Badge tone={statusTone(selected.status)} dot>
                {queryStatusLabel(selected.status)}
              </Badge>
              <Badge tone="neutral">Задержка: {selected.latency_ms} мс</Badge>
              {selected.model && <Badge tone="brand">{selected.model.split("/").pop()}</Badge>}
              {selected.top_score !== null && selected.top_score !== undefined && (
                <Badge tone="violet">Лучшее сходство: {Math.round(selected.top_score * 100)}%</Badge>
              )}
              {(selected.prompt_tokens !== null || selected.completion_tokens !== null) && (
                <Badge tone="neutral">
                  Токены: {selected.prompt_tokens ?? 0} → {selected.completion_tokens ?? 0}
                </Badge>
              )}
            </div>

            <div className="detail-block">
              <h4>Сотрудник</h4>
              <p>
                {selected.user
                  ? `${selected.user.full_name} · ${selected.user.email} · ${roleLabel(selected.user.role)} · отдел ${selected.user.department}`
                  : "Системный запрос без привязки к пользователю"}
              </p>
            </div>

            <div className="detail-block">
              <h4>Вопрос</h4>
              <p>{selected.question}</p>
            </div>

            <div className="detail-block">
              <h4>Ответ ассистента</h4>
              {selected.answer ? (
                <div className="msg-content" style={{ fontSize: 13 }}>
                  {renderRichText(selected.answer)}
                </div>
              ) : (
                <p>{selected.error ?? "Ответ отсутствует"}</p>
              )}
            </div>

            {selected.error && selected.answer && (
              <div className="error-banner" style={{ marginBottom: 0 }}>
                {selected.error}
              </div>
            )}

            <div className="detail-block">
              <h4>Источники · {selected.sources.length}</h4>
              {selected.sources.length === 0 ? (
                <p className="muted">Контекст из документов не передавался.</p>
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: 9 }}>
                  {selected.sources.map((source) => (
                    <div
                      key={`${source.chunk_id}-${source.index}`}
                      style={{ background: "#fff", border: "1px solid var(--line)", borderRadius: 10, padding: "9px 11px" }}
                    >
                      <div style={{ display: "flex", gap: 8, alignItems: "flex-start" }}>
                        <span className="source-num">{source.index}</span>
                        <div style={{ minWidth: 0, flex: 1 }}>
                          <div style={{ fontSize: 12.5, fontWeight: 700 }}>{source.document_title}</div>
                          <div className="hint" style={{ marginTop: 2 }}>
                            {source.page_number ? `стр. ${source.page_number} · ` : ""}
                            {source.section_title ? `«${source.section_title}» · ` : ""}
                            семантика {Math.round(source.semantic_score * 100)}% · ключевые слова{" "}
                            {Math.round(source.keyword_score * 100)}%
                          </div>
                          <div style={{ fontSize: 12, color: "var(--ink-soft)", marginTop: 5, lineHeight: 1.5 }}>
                            {source.snippet}
                          </div>
                        </div>
                        {source.cited ? <Badge tone="brand">Цитата</Badge> : <Badge tone="neutral">Контекст</Badge>}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            {evaluation && (
              <div className="detail-block" style={{ background: "#f6f8ff", borderColor: "#d5defa" }}>
                <h4>Оценка LLM-судьи · {evaluation.judge_model.split("/").pop()}</h4>
                <div className="eval-scores" style={{ marginTop: 4 }}>
                  <ScoreRow label="Опора на источники" value={Number(evaluation.scores.groundedness)} />
                  <ScoreRow label="Релевантность" value={Number(evaluation.scores.relevance)} />
                  <ScoreRow label="Полнота" value={Number(evaluation.scores.completeness)} />
                  <ScoreRow label="Качество ссылок" value={Number(evaluation.scores.citation_quality)} />
                  <span
                    className={`score-pill ${
                      Number(evaluation.scores.overall) >= 4 ? "good" : Number(evaluation.scores.overall) >= 3 ? "mid" : "bad"
                    }`}
                  >
                    Итог: <b>{formatNumber(Number(evaluation.scores.overall), 1)}</b>
                  </span>
                  <span className={`score-pill ${evaluation.retrieval_hit ? "good" : "bad"}`}>
                    Поиск: <b>{evaluation.retrieval_hit ? "да" : "нет"}</b>
                  </span>
                </div>
                {evaluation.rationale && <div className="rationale">{evaluation.rationale}</div>}
              </div>
            )}
          </div>
        </Modal>
      )}
    </div>
  );
}
