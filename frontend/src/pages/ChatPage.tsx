import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import {
  CalendarDays,
  Compass,
  Copy,
  ExternalLink,
  FileText,
  MessageSquarePlus,
  PanelLeft,
  Pencil,
  Send,
  ShieldCheck,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
  Trash2,
  UserRound,
} from "lucide-react";
import { apiDelete, apiDownload, apiGet, apiPatch, apiPost, formatApiError } from "../api";
import { AnimatePresence, motion } from "motion/react";
import type {
  AskResponse,
  ConversationDetail,
  ConversationOut,
  FeedbackOut,
  MessageOut,
  Meta,
  Source,
  User,
} from "../types";
import { fileLabel, formatShortDate, renderRichText } from "../utils";
import { Badge, PageLoader, Spinner, useToast } from "../ui";

interface ChatPageProps {
  user: User;
  meta: Meta | null;
}

interface Suggestion {
  icon: typeof CalendarDays;
  text: string;
}

function suggestionsFor(user: User): Suggestion[] {
  const items: Suggestion[] = [
    {
      icon: CalendarDays,
      text: "Сколько календарных дней составляет ежегодный основной оплачиваемый отпуск?",
    },
    {
      icon: ShieldCheck,
      text: "Что обязан сделать сотрудник при подозрении на утечку корпоративных данных?",
    },
    {
      icon: Sparkles,
      text: "Как забронировать гостевой пропуск и какие документы нужны гостю?",
    },
  ];
  if (user.role === "admin" || user.department === "finance") {
    items.push({ icon: FileText, text: "Какой лимит компенсации такси в командировке?" });
  } else if (user.role === "admin" || user.department === "hr") {
    items.push({ icon: FileText, text: "Какого числа выплачивается аванс и окончательный расчёт по заработной плате?" });
  } else {
    items.push({ icon: FileText, text: "За сколько дней нужно подать заявку на удалённую работу?" });
  }
  return items;
}

export default function ChatPage({ user, meta }: ChatPageProps) {
  const toast = useToast();
  const [conversations, setConversations] = useState<ConversationOut[]>([]);
  const [loadingConversations, setLoadingConversations] = useState(true);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [detail, setDetail] = useState<ConversationDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [input, setInput] = useState("");
  const [pendingQuestion, setPendingQuestion] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [convOpen, setConvOpen] = useState(false);
  const [feedbackTarget, setFeedbackTarget] = useState<{ messageId: string; rating: number } | null>(null);
  const [feedbackComment, setFeedbackComment] = useState("");
  const [feedbackSaving, setFeedbackSaving] = useState(false);
  const [expandedSources, setExpandedSources] = useState<Record<string, boolean>>({});
  const [highlightSource, setHighlightSource] = useState<string | null>(null);

  const threadRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const highlightTimer = useRef<number | null>(null);

  const suggestions = useMemo(() => suggestionsFor(user), [user]);

  const refreshConversations = useCallback(async () => {
    const list = await apiGet<ConversationOut[]>("/api/chat/conversations");
    setConversations(list);
    return list;
  }, []);

  useEffect(() => {
    let cancelled = false;
    refreshConversations()
      .then((list) => {
        if (cancelled) return;
        if (list.length > 0) setActiveId(list[0].id);
      })
      .catch((error) => {
        if (!cancelled) toast.error(formatApiError(error));
      })
      .finally(() => {
        if (!cancelled) setLoadingConversations(false);
      });
    return () => {
      cancelled = true;
    };
  }, [refreshConversations, toast]);

  useEffect(() => {
    if (!activeId) {
      setDetail(null);
      return;
    }
    let cancelled = false;
    setLoadingDetail(true);
    setFeedbackTarget(null);
    apiGet<ConversationDetail>(`/api/chat/conversations/${activeId}`)
      .then((data) => {
        if (!cancelled) setDetail(data);
      })
      .catch((error) => {
        if (cancelled) return;
        toast.error(formatApiError(error));
        setActiveId(null);
      })
      .finally(() => {
        if (!cancelled) setLoadingDetail(false);
      });
    return () => {
      cancelled = true;
    };
  }, [activeId, toast]);

  useEffect(() => {
    const element = threadRef.current;
    if (element) {
      element.scrollTo({ top: element.scrollHeight, behavior: "smooth" });
    }
  }, [detail?.messages.length, pendingQuestion, sending]);

  useEffect(() => {
    const element = textareaRef.current;
    if (!element) return;
    element.style.height = "auto";
    element.style.height = `${Math.min(element.scrollHeight, 140)}px`;
  }, [input]);

  useEffect(
    () => () => {
      if (highlightTimer.current) window.clearTimeout(highlightTimer.current);
    },
    [],
  );

  const focusInput = () => {
    window.setTimeout(() => textareaRef.current?.focus(), 30);
  };

  const startNewChat = () => {
    if (sending) return;
    setActiveId(null);
    setDetail(null);
    setPendingQuestion(null);
    setFeedbackTarget(null);
    setConvOpen(false);
    focusInput();
  };

  const selectConversation = (conversationId: string) => {
    if (sending || conversationId === activeId) {
      setConvOpen(false);
      return;
    }
    setActiveId(conversationId);
    setConvOpen(false);
  };

  const ask = async (preset?: string) => {
    const question = (preset ?? input).trim();
    if (question.length < 2 || sending) return;
    const requestConversationId = activeId;
    setSending(true);
    setPendingQuestion(question);
    setInput("");
    setFeedbackTarget(null);
    setConvOpen(false);

    try {
      const response = await apiPost<AskResponse>("/api/chat/ask", {
        question,
        conversation_id: requestConversationId,
      });
      const targetId = response.conversation_id;
      const [list, freshDetail] = await Promise.all([
        apiGet<ConversationOut[]>("/api/chat/conversations"),
        apiGet<ConversationDetail>(`/api/chat/conversations/${targetId}`),
      ]);
      setConversations(list);
      setActiveId(targetId);
      setDetail(freshDetail);
      if (response.status === "no_context") {
        toast.info("В доступных вам документах не найдено информации по этому вопросу");
      }
    } catch (error) {
      toast.error(formatApiError(error));
      setInput(question);
    } finally {
      setSending(false);
      setPendingQuestion(null);
      focusInput();
    }
  };

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    void ask();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void ask();
    }
  };

  useEffect(() => {
    const pending = sessionStorage.getItem("orientir_pending_question");
    if (pending) {
      sessionStorage.removeItem("orientir_pending_question");
      void ask(pending);
    }
    // Запускаем только один раз при открытии страницы чата.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const renameConversation = async (conversation: ConversationOut) => {
    if (sending) return;
    const title = window.prompt("Новое название диалога", conversation.title)?.trim();
    if (!title || title === conversation.title) return;
    try {
      const updated = await apiPatch<ConversationOut>(`/api/chat/conversations/${conversation.id}`, { title });
      setConversations((current) =>
        current.map((item) => (item.id === conversation.id ? { ...item, title: updated.title } : item)),
      );
      if (activeId === conversation.id) {
        setDetail((current) => (current ? { ...current, title: updated.title } : current));
      }
      toast.success("Диалог переименован");
    } catch (error) {
      toast.error(formatApiError(error));
    }
  };

  const removeConversation = async (conversation: ConversationOut) => {
    if (sending) return;
    if (!window.confirm(`Удалить диалог «${conversation.title}»? Все сообщения будут удалены.`)) return;
    try {
      await apiDelete(`/api/chat/conversations/${conversation.id}`);
      setConversations((current) => current.filter((item) => item.id !== conversation.id));
      if (activeId === conversation.id) {
        setActiveId(null);
        setDetail(null);
        setFeedbackTarget(null);
      }
      toast.success("Диалог удалён");
    } catch (error) {
      toast.error(formatApiError(error));
    }
  };

  const copyAnswer = async (content: string) => {
    try {
      await navigator.clipboard.writeText(content);
      toast.success("Ответ скопирован в буфер обмена");
    } catch {
      toast.error("Браузер не разрешил скопировать текст");
    }
  };

  const openFile = async (source: Source) => {
    try {
      await apiDownload(
        `/api/documents/${source.document_id}/file`,
        `${source.document_title}${source.file_ext}`,
        true,
      );
    } catch (error) {
      toast.error(formatApiError(error));
    }
  };

  const jumpToSource = (messageId: string, index: number) => {
    const key = `source-${messageId}-${index}`;
    setExpandedSources((current) => ({ ...current, [key]: true }));
    setHighlightSource(key);
    if (highlightTimer.current) window.clearTimeout(highlightTimer.current);
    window.setTimeout(() => {
      document.getElementById(key)?.scrollIntoView({ behavior: "smooth", block: "center" });
    }, 40);
    highlightTimer.current = window.setTimeout(() => {
      setHighlightSource((current) => (current === key ? null : current));
    }, 2400);
  };

  const openFeedback = (message: MessageOut, rating: number) => {
    setFeedbackTarget({ messageId: message.id, rating });
    setFeedbackComment(message.feedback_comment ?? "");
  };

  const submitFeedback = async () => {
    if (!feedbackTarget) return;
    setFeedbackSaving(true);
    try {
      const result = await apiPost<FeedbackOut>(`/api/chat/messages/${feedbackTarget.messageId}/feedback`, {
        rating: feedbackTarget.rating,
        comment: feedbackComment.trim() || null,
      });
      setDetail((current) =>
        current
          ? {
              ...current,
              messages: current.messages.map((message) =>
                message.id === feedbackTarget.messageId
                  ? { ...message, feedback: result.rating, feedback_comment: result.comment }
                  : message,
              ),
            }
          : current,
      );
      setFeedbackTarget(null);
      setFeedbackComment("");
      toast.success(result.rating === 1 ? "Спасибо! Оценка сохранена" : "Спасибо! Мы учтём замечание");
    } catch (error) {
      toast.error(formatApiError(error));
    } finally {
      setFeedbackSaving(false);
    }
  };

  const renderSources = (message: MessageOut) => {
    if (message.sources.length === 0) return null;
    const citedCount = message.sources.filter((source) => source.cited).length;
    return (
      <div className="sources-box">
        <div className="sources-title">
          <span>Источники · {message.sources.length}</span>
          <span style={{ fontWeight: 550, textTransform: "none", letterSpacing: 0 }}>
            {citedCount > 0 ? `Использовано в ответе: ${citedCount}` : "Переданы модели как контекст"}
          </span>
        </div>
        {message.sources.map((source) => {
          const key = `source-${message.id}-${source.index}`;
          const expanded = Boolean(expandedSources[key]);
          return (
            <div
              id={key}
              key={key}
              className={`source-item ${source.cited ? "" : "uncited"} ${
                highlightSource === key ? "highlight" : ""
              } ${expanded ? "expanded" : ""}`}
            >
              <div className="source-head">
                <span className="source-num">{source.index}</span>
                <div className="source-title">{source.document_title}</div>
                {source.cited ? <Badge tone="brand">Цитата</Badge> : <Badge tone="neutral">Контекст</Badge>}
              </div>
              <div className="source-meta">
                <span className={`file-badge ${source.file_ext.replace(".", "")}`}>{fileLabel(source.file_ext)}</span>
                {source.page_number && <span>стр. {source.page_number}</span>}
                {source.section_title && <span>«{source.section_title}»</span>}
                <span>сходство {Math.round(source.semantic_score * 100)}%</span>
                {source.keyword_score > 0 && <span>ключевые слова {Math.round(source.keyword_score * 100)}%</span>}
              </div>
              <div className="source-snippet">{source.snippet}</div>
              <div className="source-actions">
                <button type="button" className="msg-action-btn" onClick={() => void openFile(source)}>
                  <ExternalLink size={12} /> Открыть документ
                </button>
                {source.snippet.length > 230 && (
                  <button
                    type="button"
                    className="msg-action-btn"
                    onClick={() =>
                      setExpandedSources((current) => ({ ...current, [key]: !current[key] }))
                    }
                  >
                    {expanded ? "Свернуть фрагмент" : "Показать фрагмент полностью"}
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>
    );
  };

  const renderAssistantMessage = (message: MessageOut) => {
    const isNoContext = !message.model && message.sources.length === 0;
    const isFeedbackOpen = feedbackTarget?.messageId === message.id;
    return (
      <motion.div
        className={`msg assistant ${isNoContext ? "no-context" : ""}`}
        key={message.id}
        initial={{ opacity: 0, y: 8 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.22, ease: [0.2, 0, 0, 1] }}
      >
        <div className="msg-avatar">
          <Compass size={17} strokeWidth={2} />
        </div>
        <div className="msg-body">
          <div className="msg-bubble">
            <div className="msg-content">{renderRichText(message.content, (index) => jumpToSource(message.id, index))}</div>
          </div>

          <div className="msg-meta">
            {isNoContext ? (
              <Badge tone="warning">Нет данных в документах</Badge>
            ) : (
              message.model && <span>{message.model.split("/").pop()}</span>
            )}
            <span>{formatShortDate(message.created_at)}</span>
            <div className="msg-actions" style={{ marginLeft: "auto" }}>
              <button type="button" className="msg-action-btn" onClick={() => void copyAnswer(message.content)}>
                <Copy size={13} /> Копировать
              </button>
              <button
                type="button"
                className={`msg-action-btn ${message.feedback === 1 ? "active-up" : ""}`}
                onClick={() => openFeedback(message, 1)}
                title="Ответ полезен"
              >
                <ThumbsUp size={13} /> Полезно
              </button>
              <button
                type="button"
                className={`msg-action-btn ${message.feedback === -1 ? "active-down" : ""}`}
                onClick={() => openFeedback(message, -1)}
                title="Ответ не помог"
              >
                <ThumbsDown size={13} /> Не помогло
              </button>
            </div>
          </div>

          {isFeedbackOpen && feedbackTarget && (
            <div className="feedback-box">
              <div style={{ fontSize: 12.5, fontWeight: 650, color: "var(--ink-soft)" }}>
                {feedbackTarget.rating === 1
                  ? "Что понравилось в ответе? Комментарий необязателен."
                  : "Что оказалось не так? Опишите проблему — это поможет улучшить базу знаний."}
              </div>
              <textarea
                className="textarea"
                placeholder={
                  feedbackTarget.rating === 1
                    ? "Например: точный ответ и понятные ссылки на регламент"
                    : "Например: ответ неполный или ссылка не относится к вопросу"
                }
                value={feedbackComment}
                onChange={(event) => setFeedbackComment(event.target.value)}
                maxLength={1000}
              />
              <div className="feedback-box-actions">
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => {
                    setFeedbackTarget(null);
                    setFeedbackComment("");
                  }}
                >
                  Отмена
                </button>
                <button
                  type="button"
                  className={`btn btn-sm ${feedbackTarget.rating === 1 ? "btn-primary" : "btn-danger-solid"}`}
                  disabled={feedbackSaving}
                  onClick={() => void submitFeedback()}
                >
                  {feedbackSaving && <Spinner size={14} />}
                  Сохранить оценку
                </button>
              </div>
            </div>
          )}

          {renderSources(message)}
        </div>
      </motion.div>
    );
  };

  const activeTitle = detail?.title ?? "Новый диалог";
  const shortModel = meta?.llm_model.split("/").pop() ?? "локальная модель Ollama";
  const showWelcome = !loadingDetail && !(detail?.messages.length ?? 0) && !pendingQuestion && !sending;

  return (
    <div className="chat-page">
      <div className="chat-layout">
        <aside className={`chat-sidebar ${convOpen ? "open" : ""}`}>
          <div className="chat-sidebar-head">
            <div className="chat-sidebar-title">
              <span>Мои диалоги</span>
              <span>{conversations.length}</span>
            </div>
            <button type="button" className="btn btn-primary" onClick={startNewChat} disabled={sending}>
              <MessageSquarePlus size={16} /> Новый диалог
            </button>
          </div>
          <div className="conv-list">
            {loadingConversations ? (
              <div className="page-loader" style={{ padding: "28px 10px" }}>
                <Spinner size={20} />
              </div>
            ) : conversations.length === 0 ? (
              <div className="empty-state" style={{ padding: "28px 12px" }}>
                <div className="empty-icon">
                  <MessageSquarePlus size={22} />
                </div>
                <h4 style={{ fontSize: 14 }}>Диалогов пока нет</h4>
                <p>Задайте первый вопрос — история сохранится здесь.</p>
              </div>
            ) : (
              conversations.map((conversation) => (
                <div
                  key={conversation.id}
                  role="button"
                  tabIndex={0}
                  className={`conv-item ${activeId === conversation.id ? "active" : ""}`}
                  onClick={() => selectConversation(conversation.id)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      selectConversation(conversation.id);
                    }
                  }}
                  title={conversation.title}
                >
                  <div className="conv-title">{conversation.title}</div>
                  <div className="conv-meta">
                    {formatShortDate(conversation.updated_at)} · {conversation.message_count} сообщ.
                  </div>
                  <div className="conv-actions">
                    <button
                      type="button"
                      className="icon-btn"
                      title="Переименовать"
                      onClick={(event) => {
                        event.stopPropagation();
                        void renameConversation(conversation);
                      }}
                    >
                      <Pencil size={13} />
                    </button>
                    <button
                      type="button"
                      className="icon-btn danger"
                      title="Удалить диалог"
                      onClick={(event) => {
                        event.stopPropagation();
                        void removeConversation(conversation);
                      }}
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        </aside>

        <section className="chat-main">
          <div className="chat-head">
            <div className="chat-head-left">
              <button
                type="button"
                className="icon-btn chat-mobile-conv-btn"
                onClick={() => setConvOpen((value) => !value)}
                aria-label="Список диалогов"
              >
                <PanelLeft size={18} />
              </button>
              <div style={{ minWidth: 0 }}>
                <h3>{activeTitle}</h3>
                <p>
                  {shortModel} · гибридный поиск по доступным вам документам
                </p>
              </div>
            </div>
            <Badge tone="teal">
              <ShieldCheck size={12} /> Доступ по ACL
            </Badge>
          </div>

          <div className="chat-thread" ref={threadRef}>
            {loadingDetail && !detail ? (
              <PageLoader label="Загружаем диалог…" />
            ) : showWelcome ? (
              <div className="chat-welcome">
                <div className="welcome-orb">
                  <Sparkles size={28} />
                </div>
                <h2>Чем помочь по базе знаний?</h2>
                <p>
                  Спросите обычными словами — ассистент найдёт релевантные фрагменты в доступных вам документах,
                  ответит локальной моделью и покажет источники. Если данных нет, он честно об этом скажет.
                </p>
                <div className="suggestion-grid">
                  {suggestions.map((suggestion) => {
                    const Icon = suggestion.icon;
                    return (
                      <button
                        type="button"
                        key={suggestion.text}
                        className="suggestion-card"
                        onClick={() => void ask(suggestion.text)}
                      >
                        <Icon size={16} />
                        <span>{suggestion.text}</span>
                      </button>
                    );
                  })}
                </div>
              </div>
            ) : (
              <div className="messages">
                <AnimatePresence initial={false}>
                  {detail?.messages.map((message) =>
                    message.role === "assistant" ? (
                      renderAssistantMessage(message)
                    ) : (
                      <motion.div
                        className="msg user"
                        key={message.id}
                        initial={{ opacity: 0, y: 8 }}
                        animate={{ opacity: 1, y: 0 }}
                        transition={{ duration: 0.22, ease: [0.2, 0, 0, 1] }}
                      >
                        <div className="msg-avatar">
                          <UserRound size={16} />
                        </div>
                        <div className="msg-body">
                          <div className="msg-bubble">
                            <div className="msg-content">{renderRichText(message.content)}</div>
                          </div>
                          <div className="msg-meta">{formatShortDate(message.created_at)}</div>
                        </div>
                      </motion.div>
                    ),
                  )}

                  {pendingQuestion && (
                    <motion.div
                      className="msg user"
                      key="pending-question"
                      initial={{ opacity: 0, y: 8 }}
                      animate={{ opacity: 1, y: 0 }}
                      transition={{ duration: 0.22, ease: [0.2, 0, 0, 1] }}
                    >
                      <div className="msg-avatar">
                        <UserRound size={16} />
                      </div>
                      <div className="msg-body">
                        <div className="msg-bubble">
                          <div className="msg-content">{renderRichText(pendingQuestion)}</div>
                        </div>
                        <div className="msg-meta">отправляется…</div>
                      </div>
                    </motion.div>
                  )}

                  {sending && (
                    <motion.div
                      className="msg assistant"
                      key="sending-indicator"
                      initial={{ opacity: 0, y: 8 }}
                      animate={{ opacity: 1, y: 0 }}
                      transition={{ duration: 0.22, ease: [0.2, 0, 0, 1] }}
                    >
                      <div className="msg-avatar">
                        <Compass size={17} strokeWidth={2} />
                      </div>
                      <div className="msg-body">
                        <div className="msg-bubble">
                          <div className="typing-bubble">
                            <span className="typing-dots">
                              <i />
                              <i />
                              <i />
                            </span>
                            Ищу фрагменты в документах и формирую ответ…
                          </div>
                        </div>
                      </div>
                    </motion.div>
                  )}
                </AnimatePresence>
              </div>
            )}
          </div>

          <div className="chat-composer">
            <form className="composer-box" onSubmit={onSubmit}>
              <textarea
                ref={textareaRef}
                rows={1}
                placeholder="Задайте вопрос по документам компании…"
                value={input}
                onChange={(event) => setInput(event.target.value)}
                onKeyDown={onKeyDown}
                disabled={sending}
                maxLength={2000}
                aria-label="Вопрос ассистенту"
              />
              <button
                type="submit"
                className="composer-send"
                disabled={sending || input.trim().length < 2}
                aria-label="Отправить вопрос"
                title="Отправить (Enter)"
              >
                {sending ? <Spinner size={18} /> : <Send size={18} />}
              </button>
            </form>
            <div className="composer-hint">
              <span>Enter — отправить, Shift + Enter — новая строка</span>
              <span>Ответы формируются локально и могут содержать неточности — сверяйтесь с источниками</span>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
