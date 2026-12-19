import { useState, type FormEvent } from "react";
import { ExternalLink, FileSearch, Layers, Search, Sparkles, Zap } from "lucide-react";
import { apiDownload, apiPost, formatApiError } from "../api";
import type { Meta, SearchResponse, SearchResult } from "../types";
import { fileLabel, formatPercent } from "../utils";
import { Badge, EmptyState, ErrorBanner, Spinner, useToast } from "../ui";

interface SearchPageProps {
  meta: Meta | null;
}

const HINTS = ["отпуск и отсутствия", "гостевой пропуск", "командировочные расходы", "утечка данных"];

export default function SearchPage({ meta }: SearchPageProps) {
  const toast = useToast();
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<"hybrid" | "semantic">("hybrid");
  const [topK, setTopK] = useState(8);
  const [response, setResponse] = useState<SearchResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const runSearch = async (searchQuery?: string, searchMode = mode) => {
    const text = (searchQuery ?? query).trim();
    if (text.length < 2) {
      setError("Введите поисковый запрос длиной хотя бы 2 символа");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const data = await apiPost<SearchResponse>("/api/search", {
        query: text,
        top_k: topK,
        mode: searchMode,
      });
      setResponse(data);
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setLoading(false);
    }
  };

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    void runSearch();
  };

  const applyHint = (hint: string) => {
    setQuery(hint);
    void runSearch(hint);
  };

  const askAssistant = (question: string) => {
    sessionStorage.setItem("orientir_pending_question", question);
    window.location.hash = "#/chat";
  };

  const openSource = async (item: SearchResult) => {
    try {
      await apiDownload(`/api/documents/${item.document_id}/file`, `${item.document_title}${item.file_ext}`, true);
    } catch (err) {
      toast.error(formatApiError(err));
    }
  };

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>Поиск по базе знаний</h1>
          <p>
            Семантический и гибридный поиск по фрагментам документов. В выдачу попадают только документы,
            доступные вашей роли и подразделению.
          </p>
        </div>
      </div>

      <section className="search-hero">
        <form className="search-form" onSubmit={onSubmit}>
          <div className="search-input-wrap">
            <Search size={19} />
            <input
              className="input"
              placeholder="Например: за сколько дней нужно подать заявку на удалённую работу?"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              maxLength={2000}
              autoFocus
            />
          </div>
          <button className="btn btn-primary btn-lg" type="submit" disabled={loading}>
            {loading ? <Spinner size={17} /> : <Search size={17} />}
            Найти
          </button>
        </form>

        <div className="search-options">
          <div className="segmented" role="group" aria-label="Режим поиска">
            <button
              type="button"
              className={mode === "hybrid" ? "active" : ""}
              onClick={() => setMode("hybrid")}
            >
              Гибридный
            </button>
            <button
              type="button"
              className={mode === "semantic" ? "active" : ""}
              onClick={() => setMode("semantic")}
            >
              Семантический
            </button>
          </div>
          <div className="field" style={{ flexDirection: "row", alignItems: "center", gap: 7 }}>
            <span className="hint">Фрагментов:</span>
            <select
              className="select"
              style={{ width: 72, padding: "6px 8px" }}
              value={topK}
              onChange={(event) => setTopK(Number(event.target.value))}
            >
              {[3, 5, 8, 12, 16].map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </div>
          <span className="hint" style={{ marginLeft: "auto" }}>
            {mode === "hybrid"
              ? "pgvector + полнотекстовый поиск PostgreSQL (RRF)"
              : "Только векторное сходство pgvector"}
            {meta ? ` · ${meta.embed_model} (${meta.embedding_dim} измерений)` : ""}
          </span>
        </div>

        <div className="search-options" style={{ marginTop: 10 }}>
          <span className="hint" style={{ fontWeight: 650 }}>Примеры запросов:</span>
          {HINTS.map((hint) => (
            <button
              type="button"
              key={hint}
              className="check-pill"
              onClick={() => applyHint(hint)}
              disabled={loading}
            >
              {hint}
            </button>
          ))}
        </div>
      </section>

      {error && (
        <div style={{ marginTop: 16 }}>
          <ErrorBanner message={error} onRetry={() => void runSearch()} />
        </div>
      )}

      {response && (
        <>
          <div className="search-meta">
            <div>
              <h2>
                Результаты по запросу «{response.query}»
              </h2>
              <p>
                Найдено фрагментов: {response.total} · режим:{" "}
                {response.mode === "hybrid" ? "гибридный" : "семантический"} · время: {response.latency_ms} мс
              </p>
            </div>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => askAssistant(response.query)}
            >
              <Sparkles size={14} /> Спросить ассистента
            </button>
          </div>

          {response.results.length === 0 ? (
            <div className="card">
              <EmptyState
                icon={<FileSearch size={24} />}
                title="Ничего не найдено"
                text="Попробуйте переформулировать запрос, использовать другие ключевые слова или изменить режим поиска. Возможно, нужный документ вам недоступен."
              />
            </div>
          ) : (
            <div className="result-list">
              {response.results.map((item, index) => (
                <article className="result-card" key={item.chunk_id}>
                  <div className="result-head">
                    <div className="result-head-left">
                      <span className="result-rank">{index + 1}</span>
                      <div style={{ minWidth: 0 }}>
                        <div className="result-title">{item.document_title}</div>
                        <div className="result-loc">
                          <span className={`file-badge ${item.file_ext.replace(".", "")}`}>
                            {fileLabel(item.file_ext)}
                          </span>
                          {item.page_number && <span>страница {item.page_number}</span>}
                          {item.section_title && <span>· раздел «{item.section_title}»</span>}
                        </div>
                      </div>
                    </div>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => void openSource(item)}
                    >
                      <ExternalLink size={13} /> Открыть
                    </button>
                  </div>

                  <p className="result-snippet">{item.snippet}</p>

                  <div className="result-foot">
                    <div className="score-row">
                      <span className="score-label">Семантика {formatPercent(item.semantic_score)}</span>
                      <span className="meter">
                        <span style={{ width: `${Math.max(0, Math.min(100, item.semantic_score * 100))}%` }} />
                      </span>
                    </div>
                    {response.mode === "hybrid" && (
                      <div className="score-row">
                        <span className="score-label">Ключевые слова {formatPercent(item.keyword_score)}</span>
                        <span className="meter">
                          <span style={{ width: `${Math.max(0, Math.min(100, item.keyword_score * 100))}%` }} />
                        </span>
                      </div>
                    )}
                    <Badge tone={item.match_type === "hybrid" ? "violet" : item.match_type === "keyword" ? "teal" : "brand"}>
                      {item.match_type === "hybrid" ? (
                        <>
                          <Zap size={11} /> Гибридное совпадение
                        </>
                      ) : item.match_type === "keyword" ? (
                        <>
                          <Layers size={11} /> Ключевые слова
                        </>
                      ) : (
                        <>
                          <Sparkles size={11} /> Семантическое совпадение
                        </>
                      )}
                    </Badge>
                    <span className="hint mono" title={`ID фрагмента: ${item.chunk_id}`} style={{ marginLeft: "auto" }}>
                      {item.chunk_id.slice(0, 8)}
                    </span>
                  </div>
                </article>
              ))}
            </div>
          )}
        </>
      )}

      {!response && !loading && !error && (
        <div style={{ marginTop: 18 }} className="card">
          <EmptyState
            icon={<Search size={24} />}
            title="Введите запрос или выберите пример"
            text="Гибридный поиск объединяет смысловое сходство эмбеддингов и точные совпадения слов, поэтому хорошо работает даже с длинными вопросами из нескольких предложений."
          />
        </div>
      )}
    </div>
  );
}
