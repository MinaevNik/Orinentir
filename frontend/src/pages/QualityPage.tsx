import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  Award,
  BadgeCheck,
  BookOpenCheck,
  ChevronDown,
  ChevronUp,
  CircleHelp,
  ClipboardCheck,
  FlaskConical,
  Link2,
  ListChecks,
  MessageSquareQuote,
  Play,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Target,
  ThumbsDown,
  ThumbsUp,
  Timer,
} from "lucide-react";
import { apiGet, apiPost, formatApiError } from "../api";
import type {
  EvaluationOut,
  EvaluationRunDetail,
  EvaluationRunOut,
  FeedbackAdminOut,
  GoldenQuestion,
  Overview,
} from "../types";
import { formatDate, formatNumber, formatPercent, renderRichText, roleLabel, statusLabel, stripMarkdown } from "../utils";
import { Badge, EmptyState, ErrorBanner, PageLoader, Spinner, useToast } from "../ui";

interface ScoreDef {
  key: string;
  label: string;
}

const SCORE_DEFS: ScoreDef[] = [
  { key: "groundedness", label: "Опора на источники" },
  { key: "relevance", label: "Релевантность" },
  { key: "completeness", label: "Полнота" },
  { key: "citation_quality", label: "Качество ссылок" },
  { key: "overall", label: "Итоговая оценка" },
];

function scoreValue(scores: Record<string, number | string | null>, key: string): number | null {
  const raw = scores?.[key];
  if (raw === null || raw === undefined) return null;
  const value = Number(raw);
  return Number.isFinite(value) ? value : null;
}

function scoreTone(value: number | null): "good" | "mid" | "bad" | "none" {
  if (value === null) return "none";
  if (value >= 4) return "good";
  if (value >= 3) return "mid";
  return "bad";
}

function ScorePill({ label, value }: { label: string; value: number | null }) {
  return (
    <span className={`score-pill ${scoreTone(value)}`}>
      {label}: <b>{value === null ? "—" : formatNumber(value, 1)}</b>
    </span>
  );
}

function MetricCard({
  icon,
  label,
  value,
  sub,
  bar,
}: {
  icon: ReactNode;
  label: string;
  value: string;
  sub?: string;
  bar?: number | null;
}) {
  return (
    <div className="metric-card">
      <div style={{ display: "flex", alignItems: "center", gap: 7, color: "var(--muted)", marginBottom: 8 }}>
        {icon}
        <span style={{ fontSize: 11.5, fontWeight: 700 }}>{label}</span>
      </div>
      <div className="metric-value">
        {value}
        {sub && <small> {sub}</small>}
      </div>
      {bar !== undefined && bar !== null && (
        <div className="metric-bar">
          <span style={{ width: `${Math.max(0, Math.min(100, bar * 100))}%` }} />
        </div>
      )}
    </div>
  );
}

const METRIC_KEYS: Record<string, string> = {
  overall: "avg_overall",
  groundedness: "avg_groundedness",
  relevance: "avg_relevance",
  completeness: "avg_completeness",
  citation_quality: "avg_citation_quality",
  retrieval_hit_rate: "retrieval_hit_rate",
};

function averageFromRun(metrics: Record<string, number | string | null>, key: string): number | null {
  const raw = metrics?.[METRIC_KEYS[key] ?? key];
  if (raw === null || raw === undefined) return null;
  const value = Number(raw);
  return Number.isFinite(value) ? value : null;
}

export default function QualityPage() {
  const toast = useToast();
  const [overview, setOverview] = useState<Overview | null>(null);
  const [runs, setRuns] = useState<EvaluationRunOut[]>([]);
  const [golden, setGolden] = useState<GoldenQuestion[]>([]);
  const [feedbacks, setFeedbacks] = useState<FeedbackAdminOut[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [runDetail, setRunDetail] = useState<EvaluationRunDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [starting, setStarting] = useState(false);
  const [goldenOpen, setGoldenOpen] = useState(false);
  const [showExpected, setShowExpected] = useState<Record<string, boolean>>({});
  const detailRequest = useRef(0);

  const loadBase = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const [overviewData, runsData, goldenData, feedbackData] = await Promise.all([
        apiGet<Overview>("/api/admin/overview"),
        apiGet<EvaluationRunOut[]>("/api/admin/evaluations/runs"),
        apiGet<GoldenQuestion[]>("/api/admin/evaluations/golden"),
        apiGet<FeedbackAdminOut[]>("/api/admin/feedback?limit=50"),
      ]);
      setOverview(overviewData);
      setRuns(runsData);
      setGolden(goldenData);
      setFeedbacks(feedbackData);
      setError(null);
      setSelectedRunId((current) => current ?? runsData[0]?.id ?? null);
    } catch (err) {
      if (!silent) setError(formatApiError(err));
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadBase();
  }, [loadBase]);

  const loadRunDetail = useCallback(
    async (runId: string, silent = false) => {
      const requestId = ++detailRequest.current;
      if (!silent) setDetailLoading(true);
      try {
        const data = await apiGet<EvaluationRunDetail>(`/api/admin/evaluations/runs/${runId}`);
        if (requestId === detailRequest.current) setRunDetail(data);
        return data;
      } catch (err) {
        if (!silent && requestId === detailRequest.current) toast.error(formatApiError(err));
        return null;
      } finally {
        if (!silent && requestId === detailRequest.current) setDetailLoading(false);
      }
    },
    [toast],
  );

  useEffect(() => {
    if (!selectedRunId) {
      setRunDetail(null);
      return;
    }
    setRunDetail(null);
    void loadRunDetail(selectedRunId);
  }, [selectedRunId, loadRunDetail]);

  const hasRunning = useMemo(
    () => runs.some((run) => run.status === "running") || runDetail?.status === "running",
    [runs, runDetail],
  );

  useEffect(() => {
    if (!hasRunning) return;
    const timer = window.setInterval(() => {
      void loadBase(true);
      if (selectedRunId) {
        void loadRunDetail(selectedRunId, true).then((data) => {
          if (data && data.status !== "running") {
            void loadBase(true);
          }
        });
      }
    }, 2500);
    return () => window.clearInterval(timer);
  }, [hasRunning, loadBase, loadRunDetail, selectedRunId]);

  const startRun = async () => {
    setStarting(true);
    try {
      const created = await apiPost<EvaluationRunOut>("/api/admin/evaluations/runs");
      toast.info("Запущен прогон оценки по эталонным вопросам");
      setRuns((current) => [created, ...current]);
      setSelectedRunId(created.id);
      setRunDetail(null);
      void loadBase(true);
    } catch (err) {
      toast.error(formatApiError(err));
    } finally {
      setStarting(false);
    }
  };

  const refreshAll = async () => {
    await loadBase();
    if (selectedRunId) await loadRunDetail(selectedRunId);
    toast.success("Данные оценки качества обновлены");
  };

  if (loading && !overview) {
    return <PageLoader label="Загружаем метрики качества…" />;
  }

  const selectedRunFromList = runs.find((run) => run.id === selectedRunId) ?? null;
  const detail: EvaluationRunOut | EvaluationRunDetail | null = runDetail ?? selectedRunFromList;
  const detailEvaluations: EvaluationOut[] =
    runDetail && runDetail.id === selectedRunId ? runDetail.evaluations : [];
  const metrics = detail?.metrics ?? {};
  const overall = averageFromRun(metrics, "overall") ?? overview?.avg_overall ?? null;
  const grounded = averageFromRun(metrics, "groundedness") ?? overview?.avg_groundedness ?? null;
  const relevance = averageFromRun(metrics, "relevance") ?? overview?.avg_relevance ?? null;
  const completeness = averageFromRun(metrics, "completeness") ?? overview?.avg_completeness ?? null;
  const citation = averageFromRun(metrics, "citation_quality") ?? overview?.avg_citation_quality ?? null;
  const hitRate = averageFromRun(metrics, "retrieval_hit_rate") ?? overview?.retrieval_hit_rate ?? null;
  const positive = (overview?.feedback_up ?? 0) + (overview?.feedback_down ?? 0);

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>Оценка качества ответов</h1>
          <p>
            Автоматическая оценка ответов локальной LLM-судьёй по эталонному набору вопросов, метрики RAG-конвейера и
            обратная связь сотрудников.
          </p>
        </div>
        <div className="page-actions">
          <button type="button" className="btn btn-secondary" onClick={() => void refreshAll()} disabled={loading}>
            <RefreshCw size={15} className={loading ? "spin" : ""} /> Обновить
          </button>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => void startRun()}
            disabled={starting || hasRunning}
          >
            {starting || hasRunning ? <Spinner size={15} /> : <Play size={15} />}
            {hasRunning ? "Прогон выполняется…" : "Запустить оценку"}
          </button>
        </div>
      </div>

      {error && <ErrorBanner message={error} onRetry={() => void loadBase()} />}

      <div className="metric-grid">
        <MetricCard
          icon={<Award size={15} />}
          label="Итоговая оценка"
          value={overall === null ? "—" : formatNumber(overall, 2)}
          sub="/ 5"
          bar={overall === null ? null : overall / 5}
        />
        <MetricCard
          icon={<ShieldCheck size={15} />}
          label="Опора на источники"
          value={grounded === null ? "—" : formatNumber(grounded, 2)}
          sub="/ 5"
          bar={grounded === null ? null : grounded / 5}
        />
        <MetricCard
          icon={<Target size={15} />}
          label="Релевантность"
          value={relevance === null ? "—" : formatNumber(relevance, 2)}
          sub="/ 5"
          bar={relevance === null ? null : relevance / 5}
        />
        <MetricCard
          icon={<ListChecks size={15} />}
          label="Полнота"
          value={completeness === null ? "—" : formatNumber(completeness, 2)}
          sub="/ 5"
          bar={completeness === null ? null : completeness / 5}
        />
        <MetricCard
          icon={<Link2 size={15} />}
          label="Качество ссылок"
          value={citation === null ? "—" : formatNumber(citation, 2)}
          sub="/ 5"
          bar={citation === null ? null : citation / 5}
        />
        <MetricCard
          icon={<Target size={15} />}
          label="Найдена нужная статья"
          value={hitRate === null ? "—" : formatPercent(hitRate, 0)}
          bar={hitRate}
        />
      </div>

      <div className="quality-grid">
        <div style={{ display: "flex", flexDirection: "column", gap: 16, minWidth: 0 }}>
          <section className="card card-pad">
            <div className="section-head">
              <div>
                <h2>Результаты прогона</h2>
                <p>
                  {detail
                    ? `Модель-судья: ${detail.judge_model} · ${detail.completed_items} из ${detail.total_items} вопросов`
                    : "Запустите оценку, чтобы получить подробный отчёт по эталонным вопросам."}
                </p>
              </div>
              {detail && (
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                  <Badge
                    tone={
                      detail.status === "completed" ? "success" : detail.status === "running" ? "warning" : "danger"
                    }
                    dot
                  >
                    {statusLabel(detail.status)}
                  </Badge>
                  <Badge tone="neutral">
                    <Timer size={11} /> {formatDate(detail.finished_at ?? detail.created_at)}
                  </Badge>
                </div>
              )}
            </div>

            {!detail ? (
              <EmptyState
                icon={<ClipboardCheck size={26} />}
                title="Оценок ещё не было"
                text="Нажмите «Запустить оценку» — ассистент ответит на каждый вопрос из эталонного набора, а локальная модель-судья сверит ответ с ожидаемым и источниками."
                action={
                  <button type="button" className="btn btn-primary" onClick={() => void startRun()} disabled={starting}>
                    <Play size={15} /> Запустить первую оценку
                  </button>
                }
              />
            ) : (
              <>
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 14 }}>
                  <Badge tone="brand">
                    {detail.creator ? `Автор: ${detail.creator.full_name}` : "Автор: —"}
                  </Badge>
                  <Badge tone="neutral">Вопросов: {detail.total_items}</Badge>
                  {metrics.avg_latency_ms !== undefined && metrics.avg_latency_ms !== null && (
                    <Badge tone="neutral">
                      Среднее время ответа: {formatNumber(Number(metrics.avg_latency_ms), 0)} мс
                    </Badge>
                  )}
                </div>

                {detail.status === "running" && (
                  <div style={{ marginBottom: 14 }}>
                    <div className="run-progress">
                      <span
                        style={{
                          width: `${detail.total_items ? (detail.completed_items / detail.total_items) * 100 : 0}%`,
                        }}
                      />
                    </div>
                    <div className="hint">
                      Оценено {detail.completed_items} из {detail.total_items}. Модель-судья обрабатывает ответы
                      последовательно — это может занять 1–3 минуты.
                    </div>
                  </div>
                )}

                {detail.status === "failed" && (
                  <ErrorBanner message={detail.error ?? "Прогон завершился ошибкой"} />
                )}

                {detail.status === "completed" && (
                  <div className="eval-scores" style={{ marginTop: 0 }}>
                    {SCORE_DEFS.map((item) => (
                      <ScorePill key={item.key} label={item.label} value={averageFromRun(metrics, item.key)} />
                    ))}
                  </div>
                )}

                {detailLoading && !runDetail ? (
                  <PageLoader label="Загружаем подробности прогона…" />
                ) : detailEvaluations.length > 0 ? (
                  <div className="eval-list">
                    {detailEvaluations.map((evaluation: EvaluationOut) => {
                      const expectedShown = Boolean(showExpected[evaluation.id]);
                      return (
                        <article className="eval-card" key={evaluation.id}>
                          <div className="eval-head">
                            <div style={{ display: "flex", gap: 10, minWidth: 0 }}>
                              <span className="result-rank" style={{ flexShrink: 0 }}>
                                {evaluation.retrieval_hit ? <BadgeCheck size={15} /> : <CircleHelp size={15} />}
                              </span>
                              <div style={{ minWidth: 0 }}>
                                <div className="eval-question">{evaluation.question}</div>
                                <div className="hint" style={{ marginTop: 3 }}>
                                  {evaluation.retrieval_hit ? "Нужный документ найден" : "Нужный документ не найден"} ·{" "}
                                  {evaluation.latency_ms} мс · {evaluation.judge_model.split("/").pop()}
                                </div>
                              </div>
                            </div>
                            <Badge
                              tone={
                                (scoreValue(evaluation.scores, "overall") ?? 0) >= 4
                                  ? "success"
                                  : (scoreValue(evaluation.scores, "overall") ?? 0) >= 3
                                    ? "warning"
                                    : "danger"
                              }
                            >
                              {formatNumber(scoreValue(evaluation.scores, "overall"), 1)} / 5
                            </Badge>
                          </div>

                          <div className="eval-scores">
                            {SCORE_DEFS.map((item) => (
                              <ScorePill
                                key={item.key}
                                label={item.label}
                                value={scoreValue(evaluation.scores, item.key)}
                              />
                            ))}
                            <span className={`score-pill ${evaluation.retrieval_hit ? "good" : "bad"}`}>
                              Поиск: <b>{evaluation.retrieval_hit ? "да" : "нет"}</b>
                            </span>
                          </div>

                          <div className="eval-answer">{renderRichText(evaluation.answer)}</div>

                          {evaluation.expected_answer && (
                            <div style={{ marginTop: 9 }}>
                              <button
                                type="button"
                                className="msg-action-btn"
                                onClick={() =>
                                  setShowExpected((current) => ({
                                    ...current,
                                    [evaluation.id]: !current[evaluation.id],
                                  }))
                                }
                              >
                                {expectedShown ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                                {expectedShown ? "Скрыть эталонный ответ" : "Показать эталонный ответ"}
                              </button>
                              {expectedShown && (
                                <div className="detail-block" style={{ marginTop: 6 }}>
                                  <h4>Эталонный ответ</h4>
                                  <p>{evaluation.expected_answer}</p>
                                </div>
                              )}
                            </div>
                          )}

                          {evaluation.rationale && (
                            <div className="rationale">
                              <strong>Комментарий судьи: </strong>
                              {evaluation.rationale}
                            </div>
                          )}
                        </article>
                      );
                    })}
                  </div>
                ) : detail.status === "completed" ? (
                  <EmptyState
                    icon={<ClipboardCheck size={24} />}
                    title="В прогоне нет записей"
                    text="Попробуйте запустить оценку повторно."
                  />
                ) : null}
              </>
            )}
          </section>

          <section className="card card-pad">
            <div className="section-head">
              <div>
                <h2>Обратная связь сотрудников</h2>
                <p>
                  Оценки «полезно / не помогло» из чата. Удовлетворённость:{" "}
                  {overview?.satisfaction_rate === null || overview?.satisfaction_rate === undefined
                    ? "—"
                    : formatPercent(overview.satisfaction_rate, 0)}
                </p>
              </div>
              <div style={{ display: "flex", gap: 8 }}>
                <Badge tone="success">
                  <ThumbsUp size={12} /> {overview?.feedback_up ?? 0}
                </Badge>
                <Badge tone="danger">
                  <ThumbsDown size={12} /> {overview?.feedback_down ?? 0}
                </Badge>
              </div>
            </div>

            {feedbacks.length === 0 ? (
              <EmptyState
                icon={<MessageSquareQuote size={24} />}
                title="Обратной связи пока нет"
                text="Оцените ответы ассистента в чате кнопками «Полезно» или «Не помогло» — отзывы появятся здесь."
              />
            ) : (
              <div>
                {feedbacks.map((item) => (
                  <div className="feedback-card" key={item.id}>
                    <span className={`feedback-icon ${item.rating === 1 ? "up" : "down"}`}>
                      {item.rating === 1 ? <ThumbsUp size={16} /> : <ThumbsDown size={16} />}
                    </span>
                    <div style={{ minWidth: 0, flex: 1 }}>
                      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
                        <strong style={{ fontSize: 13 }}>{item.user?.full_name ?? "Пользователь"}</strong>
                        <span className="hint">
                          {item.user ? `${roleLabel(item.user.role)} · ${item.user.department}` : ""} ·{" "}
                          {formatDate(item.created_at)}
                        </span>
                      </div>
                      {item.question && (
                        <div style={{ fontSize: 12.5, fontWeight: 650, marginTop: 5 }}>
                          Вопрос: {item.question}
                        </div>
                      )}
                      {item.answer_excerpt && <div className="answer-preview">{stripMarkdown(item.answer_excerpt)}</div>}
                      {item.comment && (
                        <div className="rationale" style={{ marginTop: 6 }}>
                          «{item.comment}»
                        </div>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>

        <aside style={{ display: "flex", flexDirection: "column", gap: 16, minWidth: 0 }}>
          <section className="card card-pad">
            <div className="section-head">
              <div>
                <h2>История прогонов</h2>
                <p>
                  Всего прогонов: {overview?.runs_count ?? runs.length}
                  {overview?.last_run_at ? ` · последний ${formatDate(overview.last_run_at)}` : ""}
                </p>
              </div>
            </div>

            {runs.length === 0 ? (
              <div className="hint">Прогонов ещё не было.</div>
            ) : (
              <div className="run-list">
                {runs.map((run) => {
                  const runOverall = averageFromRun(run.metrics, "overall");
                  return (
                    <button
                      type="button"
                      key={run.id}
                      className={`run-item ${selectedRunId === run.id ? "active" : ""}`}
                      onClick={() => setSelectedRunId(run.id)}
                    >
                      <div style={{ minWidth: 0 }}>
                        <div className="run-date">{formatDate(run.created_at)}</div>
                        <div className="run-sub">
                          {run.completed_items}/{run.total_items} вопросов ·{" "}
                          {run.judge_model.split("/").pop()}
                        </div>
                      </div>
                      <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 4 }}>
                        <Badge
                          tone={
                            run.status === "completed" ? "success" : run.status === "running" ? "warning" : "danger"
                          }
                          dot
                        >
                          {statusLabel(run.status)}
                        </Badge>
                        {runOverall !== null && (
                          <span className="hint" style={{ fontWeight: 700 }}>
                            {formatNumber(runOverall, 2)} / 5
                          </span>
                        )}
                      </div>
                    </button>
                  );
                })}
              </div>
            )}
          </section>

          <section className="card card-pad">
            <div className="section-head">
              <div>
                <h2>Как считается оценка</h2>
                <p>Методика LLM-судьи и обратной связи.</p>
              </div>
            </div>
            <div className="form-stack" style={{ gap: 11 }}>
              <div style={{ display: "flex", gap: 9 }}>
                <span className="stat-icon" style={{ width: 34, height: 34, borderRadius: 10 }}>
                  <FlaskConical size={16} />
                </span>
                <div>
                  <strong style={{ fontSize: 12.5 }}>Эталонный набор</strong>
                  <div className="hint">
                    {golden.length} вопросов с ожидаемыми ответами и документами. Проверяются ответ, ссылки и
                    попадание в целевой документ при поиске.
                  </div>
                </div>
              </div>
              <div style={{ display: "flex", gap: 9 }}>
                <span className="stat-icon teal" style={{ width: 34, height: 34, borderRadius: 10 }}>
                  <Sparkles size={16} />
                </span>
                <div>
                  <strong style={{ fontSize: 12.5 }}>Шкала 1–5</strong>
                  <div className="hint">
                    Опора на источники (нет галлюцинаций), релевантность, полнота, качество ссылок [n] и итоговая
                    оценка. Целевой уровень — не ниже 4.
                  </div>
                </div>
              </div>
              <div style={{ display: "flex", gap: 9 }}>
                <span className="stat-icon amber" style={{ width: 34, height: 34, borderRadius: 10 }}>
                  <ShieldAlert size={16} />
                </span>
                <div>
                  <strong style={{ fontSize: 12.5 }}>Обратная связь</strong>
                  <div className="hint">
                    {positive > 0
                      ? `${positive} оценок из чата. Доля положительных: ${formatPercent(overview?.satisfaction_rate ?? null, 0)}.`
                      : "Пользователи отмечают полезность ответов прямо в чате; комментарии помогают найти пробелы в базе знаний."}
                  </div>
                </div>
              </div>
            </div>
          </section>

          <section className="card card-pad">
            <button
              type="button"
              className="run-item"
              style={{ padding: 0, border: 0, background: "transparent" }}
              onClick={() => setGoldenOpen((value) => !value)}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 9 }}>
                <span className="stat-icon violet" style={{ width: 34, height: 34, borderRadius: 10 }}>
                  <BookOpenCheck size={16} />
                </span>
                <div style={{ textAlign: "left" }}>
                  <div className="run-date">Эталонные вопросы</div>
                  <div className="run-sub">{golden.length} вопросов · нажмите, чтобы {goldenOpen ? "скрыть" : "показать"}</div>
                </div>
              </div>
              {goldenOpen ? <ChevronUp size={17} /> : <ChevronDown size={17} />}
            </button>
            {goldenOpen && (
              <div style={{ marginTop: 12, display: "flex", flexDirection: "column", gap: 9 }}>
                {golden.map((item, index) => (
                  <div key={item.id} className="detail-block" style={{ padding: "10px 12px" }}>
                    <div style={{ display: "flex", gap: 7, alignItems: "baseline" }}>
                      <span className="source-num" style={{ width: 20, height: 20, fontSize: 10 }}>
                        {index + 1}
                      </span>
                      <div style={{ fontSize: 12.5, fontWeight: 650, lineHeight: 1.4 }}>{item.question}</div>
                    </div>
                    <div className="hint" style={{ marginTop: 6, marginLeft: 27 }}>
                      Ожидаемый ответ: {item.expected_answer}
                    </div>
                    <div style={{ marginTop: 6, marginLeft: 27 }}>
                      <Badge tone="neutral">Документ: {item.expected_document}</Badge>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </aside>
      </div>
    </div>
  );
}
