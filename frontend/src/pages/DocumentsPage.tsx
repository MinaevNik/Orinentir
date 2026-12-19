import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type DragEvent,
} from "react";
import {
  AlertCircle,
  CheckCircle2,
  FileText,
  FileUp,
  FolderLock,
  Globe2,
  HardDrive,
  Layers,
  Lock,
  Pencil,
  RefreshCw,
  RotateCw,
  Trash2,
  UploadCloud,
  Users,
} from "lucide-react";
import { apiDelete, apiDownload, apiGet, apiPatch, apiPost, apiRequest, formatApiError } from "../api";
import type { AclEntry, ChunkOut, Department, DocumentOut as Doc, Meta, User } from "../types";
import {
  aclSubjectLabel,
  fileLabel,
  formatBytes,
  formatDate,
  formatNumber,
  statusLabel,
} from "../utils";
import { Badge, EmptyState, ErrorBanner, Modal, PageLoader, Spinner, useToast } from "../ui";

interface DocumentsPageProps {
  user: User;
  meta: Meta | null;
}

interface AclFormState {
  visibility: "public" | "restricted";
  departments: string[];
  roles: string[];
  userIds: string[];
}

const STATUS_TONE: Record<string, "success" | "warning" | "brand" | "danger" | "neutral"> = {
  ready: "success",
  processing: "warning",
  uploaded: "brand",
  failed: "danger",
};

function toggleValue(list: string[], value: string): string[] {
  return list.includes(value) ? list.filter((item) => item !== value) : [...list, value];
}

function aclFormFromDocument(doc: Doc): AclFormState {
  const entries: AclEntry[] = doc.acl ?? [];
  return {
    visibility: doc.visibility === "restricted" ? "restricted" : "public",
    departments: entries.filter((entry) => entry.subject_type === "department").map((entry) => entry.subject_value),
    roles: entries.filter((entry) => entry.subject_type === "role").map((entry) => entry.subject_value),
    userIds: entries.filter((entry) => entry.subject_type === "user").map((entry) => entry.subject_value),
  };
}

export default function DocumentsPage({ user, meta }: DocumentsPageProps) {
  const toast = useToast();
  const departments: Department[] = meta?.departments ?? [];
  const roleEntries = useMemo(() => Object.entries(meta?.roles ?? {}), [meta]);
  const canUpload = user.role === "admin" || user.role === "manager";
  const isAdmin = user.role === "admin";

  const [documents, setDocuments] = useState<Doc[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [users, setUsers] = useState<User[]>([]);

  const [uploadOpen, setUploadOpen] = useState(false);
  const [chunksDoc, setChunksDoc] = useState<Doc | null>(null);
  const [accessDoc, setAccessDoc] = useState<Doc | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const loadDocuments = useCallback(
    async (silent = false) => {
      if (!silent) setLoading(true);
      try {
        const data = await apiGet<Doc[]>("/api/documents");
        setDocuments(data);
        setError(null);
        return data;
      } catch (err) {
        if (!silent) setError(formatApiError(err));
        return null;
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [],
  );

  useEffect(() => {
    void loadDocuments();
  }, [loadDocuments]);

  useEffect(() => {
    if (!isAdmin) return;
    apiGet<User[]>("/api/admin/users")
      .then(setUsers)
      .catch(() => undefined);
  }, [isAdmin]);

  const hasPending = documents.some((doc) => doc.status === "uploaded" || doc.status === "processing");
  useEffect(() => {
    if (!hasPending) return;
    const timer = window.setInterval(() => {
      void loadDocuments(true);
    }, 2500);
    return () => window.clearInterval(timer);
  }, [hasPending, loadDocuments]);

  const stats = useMemo(
    () => ({
      total: documents.length,
      ready: documents.filter((doc) => doc.status === "ready").length,
      pending: documents.filter((doc) => doc.status === "uploaded" || doc.status === "processing").length,
      failed: documents.filter((doc) => doc.status === "failed").length,
      chunks: documents.reduce((sum, doc) => sum + doc.chunk_count, 0),
    }),
    [documents],
  );

  const openFile = async (doc: Doc) => {
    try {
      await apiDownload(`/api/documents/${doc.id}/file`, `${doc.title}${doc.file_ext}`, true);
    } catch (err) {
      toast.error(formatApiError(err));
    }
  };

  const reindex = async (doc: Doc) => {
    setBusyId(doc.id);
    try {
      const updated = await apiPost<Doc>(`/api/documents/${doc.id}/reindex`);
      setDocuments((current) => current.map((item) => (item.id === doc.id ? updated : item)));
      toast.info(`Переиндексация запущена: «${doc.title}»`);
    } catch (err) {
      toast.error(formatApiError(err));
    } finally {
      setBusyId(null);
    }
  };

  const removeDocument = async (doc: Doc) => {
    if (!window.confirm(`Удалить документ «${doc.title}» и все его фрагменты из базы знаний?`)) return;
    setBusyId(doc.id);
    try {
      await apiDelete(`/api/documents/${doc.id}`);
      setDocuments((current) => current.filter((item) => item.id !== doc.id));
      toast.success("Документ удалён");
    } catch (err) {
      toast.error(formatApiError(err));
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>База знаний</h1>
          <p>
            Документы, доступные вашей учётной записи. Администраторы и руководители могут загружать новые файлы
            и настраивать права доступа.
          </p>
        </div>
        <div className="page-actions">
          <button type="button" className="btn btn-secondary" onClick={() => void loadDocuments()} disabled={loading}>
            <RefreshCw size={15} className={loading ? "spin" : ""} /> Обновить
          </button>
          {canUpload ? (
            <button type="button" className="btn btn-primary" onClick={() => setUploadOpen(true)}>
              <FileUp size={16} /> Загрузить документ
            </button>
          ) : (
            <span className="hint" style={{ maxWidth: 260 }}>
              Загрузка доступна руководителям и администраторам. Вы видите общедоступные документы и материалы
              вашего отдела.
            </span>
          )}
        </div>
      </div>

      <div className="stats-row">
        <div className="stat-card">
          <span className="stat-icon">
            <FileText size={19} />
          </span>
          <div>
            <div className="stat-value">{stats.total}</div>
            <div className="stat-label">Доступно документов</div>
          </div>
        </div>
        <div className="stat-card">
          <span className="stat-icon teal">
            <CheckCircle2 size={19} />
          </span>
          <div>
            <div className="stat-value">{stats.ready}</div>
            <div className="stat-label">Готовы к поиску</div>
          </div>
        </div>
        <div className="stat-card">
          <span className="stat-icon amber">
            <RotateCw size={19} />
          </span>
          <div>
            <div className="stat-value">{stats.pending}</div>
            <div className="stat-label">В обработке</div>
          </div>
        </div>
        <div className="stat-card">
          <span className="stat-icon violet">
            <Layers size={19} />
          </span>
          <div>
            <div className="stat-value">{formatNumber(stats.chunks, 0)}</div>
            <div className="stat-label">Векторных фрагментов</div>
          </div>
        </div>
      </div>

      {error && <ErrorBanner message={error} onRetry={() => void loadDocuments()} />}

      {loading ? (
        <PageLoader label="Загружаем документы…" />
      ) : documents.length === 0 ? (
        <div className="card">
          <EmptyState
            icon={<FileText size={24} />}
            title="Документов пока нет"
            text={
              canUpload
                ? "Загрузите первый регламент или инструкцию в формате PDF, DOCX или TXT — ассистент разобьёт его на фрагменты и построит векторный индекс."
                : "Для вашей учётной записи пока нет доступных документов. Обратитесь к администратору."
            }
            action={
              canUpload ? (
                <button type="button" className="btn btn-primary" onClick={() => setUploadOpen(true)}>
                  <FileUp size={16} /> Загрузить документ
                </button>
              ) : undefined
            }
          />
        </div>
      ) : (
        <div className="doc-grid">
          {documents.map((doc) => {
            const busy = busyId === doc.id;
            return (
              <article className="doc-card" key={doc.id}>
                <div className="doc-head">
                  <span className={`file-badge ${doc.file_ext.replace(".", "")}`} style={{ height: 34, minWidth: 46 }}>
                    {fileLabel(doc.file_ext)}
                  </span>
                  <div className="doc-head-main">
                    <div className="doc-title">{doc.title}</div>
                    <div className="doc-filename">
                      {doc.original_filename} · {formatBytes(doc.size_bytes)}
                    </div>
                  </div>
                </div>

                <div className="doc-acl">
                  {doc.visibility === "public" ? (
                    <Badge tone="teal">
                      <Globe2 size={11} /> Общий доступ
                    </Badge>
                  ) : (
                    <Badge tone="violet">
                      <Lock size={11} /> Ограниченный доступ
                    </Badge>
                  )}
                  <Badge tone={STATUS_TONE[doc.status] ?? "neutral"} dot>
                    {statusLabel(doc.status)}
                  </Badge>
                  {doc.can_manage && <Badge tone="neutral">Вы можете управлять</Badge>}
                </div>

                {doc.description && <p className="doc-desc">{doc.description}</p>}

                {doc.visibility === "restricted" && (
                  <div className="doc-acl">
                    {doc.acl.length === 0 ? (
                      <span className="hint">Доступ только у владельца и администратора</span>
                    ) : (
                      doc.acl.map((entry) => (
                        <Badge key={`${entry.subject_type}:${entry.subject_value}`} tone="neutral">
                          {aclSubjectLabel(entry.subject_type, entry.subject_value, departments, users)}
                        </Badge>
                      ))
                    )}
                  </div>
                )}

                <div className="doc-meta">
                  <span>
                    <Users size={12} /> {doc.owner_name}
                  </span>
                  {doc.page_count ? <span>стр.: {doc.page_count}</span> : null}
                  <span>
                    <Layers size={12} /> фрагментов: {doc.chunk_count}
                  </span>
                  {doc.embedding_model && <span>модель: {doc.embedding_model}</span>}
                  <span>обновлён: {formatDate(doc.updated_at)}</span>
                </div>

                {doc.status === "failed" && doc.error_message && (
                  <div className="doc-error">
                    <AlertCircle size={13} style={{ verticalAlign: -2, marginRight: 5 }} />
                    {doc.error_message}
                  </div>
                )}
                {(doc.status === "processing" || doc.status === "uploaded") && (
                  <div className="hint" style={{ display: "flex", alignItems: "center", gap: 7 }}>
                    <Spinner size={14} /> Извлекаем текст и считаем эмбеддинги…
                  </div>
                )}

                <div className="doc-actions">
                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => void openFile(doc)}>
                    <FileText size={13} /> Открыть
                  </button>
                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => setChunksDoc(doc)}>
                    <Layers size={13} /> Фрагменты
                  </button>
                  {doc.can_manage && (
                    <button type="button" className="btn btn-secondary btn-sm" onClick={() => setAccessDoc(doc)}>
                      <Pencil size={13} /> Доступ
                    </button>
                  )}
                  {doc.can_manage && (
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => void reindex(doc)}
                      disabled={busy || doc.status === "processing" || doc.status === "uploaded"}
                      title="Повторно извлечь текст и пересчитать эмбеддинги"
                    >
                      {busy ? <Spinner size={13} /> : <RotateCw size={13} />} Переиндексировать
                    </button>
                  )}
                  {doc.can_manage && (
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      onClick={() => void removeDocument(doc)}
                      disabled={busy}
                      title="Удалить документ"
                    >
                      <Trash2 size={13} /> Удалить
                    </button>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}

      {uploadOpen && (
        <UploadModal
          maxUploadMb={meta?.max_upload_mb ?? 25}
          departments={departments}
          roleEntries={roleEntries}
          users={isAdmin ? users : []}
          onClose={() => setUploadOpen(false)}
          onUploaded={(doc) => {
            setDocuments((current) => [doc, ...current]);
            setUploadOpen(false);
            toast.success(`Документ «${doc.title}» загружен, запущена индексация`);
          }}
        />
      )}

      {accessDoc && (
        <AccessModal
          doc={accessDoc}
          departments={departments}
          roleEntries={roleEntries}
          users={isAdmin ? users : []}
          onClose={() => setAccessDoc(null)}
          onUpdated={(updated) => {
            setDocuments((current) => current.map((item) => (item.id === updated.id ? updated : item)));
            setAccessDoc(null);
            toast.success("Права доступа обновлены");
          }}
        />
      )}

      {chunksDoc && <ChunksModal doc={chunksDoc} onClose={() => setChunksDoc(null)} />}
    </div>
  );
}

/* ── Загрузка документа ─────────────────────────────────────────────────── */

function UploadModal({
  maxUploadMb,
  departments,
  roleEntries,
  users,
  onClose,
  onUploaded,
}: {
  maxUploadMb: number;
  departments: Department[];
  roleEntries: [string, string][];
  users: User[];
  onClose: () => void;
  onUploaded: (doc: Doc) => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [visibility, setVisibility] = useState<"public" | "restricted">("public");
  const [selectedDepartments, setSelectedDepartments] = useState<string[]>([]);
  const [selectedRoles, setSelectedRoles] = useState<string[]>([]);
  const [selectedUsers, setSelectedUsers] = useState<string[]>([]);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const selectFile = (candidate: File | null) => {
    if (!candidate) return;
    const ext = candidate.name.slice(candidate.name.lastIndexOf(".")).toLowerCase();
    if (![".pdf", ".docx", ".txt"].includes(ext)) {
      setError("Поддерживаются только файлы PDF, DOCX и TXT");
      return;
    }
    if (candidate.size > maxUploadMb * 1024 * 1024) {
      setError(`Файл больше ${maxUploadMb} МБ`);
      return;
    }
    setError(null);
    setFile(candidate);
    if (!title.trim()) {
      setTitle(candidate.name.replace(/\.[^.]+$/, ""));
    }
  };

  const onDrop = (event: DragEvent<HTMLLabelElement>) => {
    event.preventDefault();
    setDragging(false);
    selectFile(event.dataTransfer.files?.[0] ?? null);
  };

  const submit = async () => {
    if (!file) {
      setError("Выберите файл PDF, DOCX или TXT");
      return;
    }
    if (visibility === "restricted" && selectedDepartments.length + selectedRoles.length + selectedUsers.length === 0) {
      setError("Для ограниченного доступа выберите хотя бы один отдел, роль или сотрудника");
      return;
    }
    setBusy(true);
    setError(null);
    const formData = new FormData();
    formData.append("file", file);
    formData.append("title", title.trim());
    formData.append("description", description.trim());
    formData.append("visibility", visibility);
    formData.append("departments", JSON.stringify(visibility === "restricted" ? selectedDepartments : []));
    formData.append("roles", JSON.stringify(visibility === "restricted" ? selectedRoles : []));
    try {
      const doc = await apiRequest<Doc>("/api/documents", { method: "POST", formData });
      onUploaded(doc);
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      title="Загрузка документа"
      subtitle="Ассистент извлечёт текст, разобьёт его на фрагменты и построит векторный индекс в pgvector."
      width={680}
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={busy}>
            Отмена
          </button>
          <button type="button" className="btn btn-primary" onClick={() => void submit()} disabled={busy}>
            {busy ? <Spinner size={15} /> : <UploadCloud size={16} />}
            {busy ? "Загружаем…" : "Загрузить и проиндексировать"}
          </button>
        </>
      }
    >
      <div className="form-stack">
        <label
          className={`upload-zone ${dragging ? "dragging" : ""}`}
          onDragOver={(event) => {
            event.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
        >
          <input
            type="file"
            accept=".pdf,.docx,.txt,application/pdf,text/plain,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            onChange={(event) => selectFile(event.target.files?.[0] ?? null)}
          />
          <UploadCloud size={26} />
          {file ? (
            <>
              <strong>{file.name}</strong>
              <span>{formatBytes(file.size)} · нажмите, чтобы выбрать другой файл</span>
            </>
          ) : (
            <>
              <strong>Перетащите файл сюда или нажмите для выбора</strong>
              <span>PDF, DOCX или TXT · до {maxUploadMb} МБ</span>
            </>
          )}
        </label>

        <div className="form-stack">
          <div className="field">
            <label htmlFor="upload-title">Название документа</label>
            <input
              id="upload-title"
              className="input"
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              placeholder="Например: Регламент командировок 2026"
              maxLength={220}
            />
          </div>
          <div className="field">
            <label htmlFor="upload-description">Краткое описание</label>
            <textarea
              id="upload-description"
              className="textarea"
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              placeholder="О чём документ — поможет коллегам быстрее ориентироваться в базе знаний"
              maxLength={2000}
              style={{ minHeight: 66 }}
            />
          </div>
        </div>

        <div className="field">
          <span className="field-label">Режим доступа</span>
          <div className="segmented" style={{ alignSelf: "flex-start" }}>
            <button
              type="button"
              className={visibility === "public" ? "active" : ""}
              onClick={() => setVisibility("public")}
            >
              <Globe2 size={12} style={{ verticalAlign: -2, marginRight: 4 }} />
              Общий доступ
            </button>
            <button
              type="button"
              className={visibility === "restricted" ? "active" : ""}
              onClick={() => setVisibility("restricted")}
            >
              <Lock size={12} style={{ verticalAlign: -2, marginRight: 4 }} />
              Ограниченный доступ
            </button>
          </div>
          <span className="hint">
            {visibility === "public"
              ? "Документ будет виден всем активным сотрудникам."
              : "Документ будет виден только выбранным отделам, ролям и сотрудникам, а также владельцу и администратору."}
          </span>
        </div>

        {visibility === "restricted" && (
          <div className="card card-pad" style={{ background: "var(--bg-soft)", display: "flex", flexDirection: "column", gap: 14 }}>
            <div className="field">
              <span className="field-label">Отделы</span>
              <div className="checkbox-grid">
                {departments.map((department) => {
                  const checked = selectedDepartments.includes(department.code);
                  return (
                    <label key={department.code} className={`check-pill ${checked ? "checked" : ""}`}>
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => setSelectedDepartments((current) => toggleValue(current, department.code))}
                      />
                      {department.label}
                    </label>
                  );
                })}
              </div>
            </div>
            <div className="field">
              <span className="field-label">Роли</span>
              <div className="checkbox-grid">
                {roleEntries.map(([code, label]) => {
                  const checked = selectedRoles.includes(code);
                  return (
                    <label key={code} className={`check-pill ${checked ? "checked" : ""}`}>
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => setSelectedRoles((current) => toggleValue(current, code))}
                      />
                      {label}
                    </label>
                  );
                })}
              </div>
            </div>
            {users.length > 0 && (
              <div className="field">
                <span className="field-label">Отдельные сотрудники</span>
                <div className="checkbox-grid" style={{ maxHeight: 130, overflowY: "auto" }}>
                  {users
                    .filter((item) => item.is_active !== false)
                    .map((item) => {
                      const checked = selectedUsers.includes(item.id);
                      return (
                        <label key={item.id} className={`check-pill ${checked ? "checked" : ""}`}>
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => setSelectedUsers((current) => toggleValue(current, item.id))}
                          />
                          {item.full_name}
                        </label>
                      );
                    })}
                </div>
              </div>
            )}
          </div>
        )}

        {error && <div className="login-error">{error}</div>}
      </div>
    </Modal>
  );
}

/* ── Настройка доступа ──────────────────────────────────────────────────── */

function AccessModal({
  doc,
  departments,
  roleEntries,
  users,
  onClose,
  onUpdated,
}: {
  doc: Doc;
  departments: Department[];
  roleEntries: [string, string][];
  users: User[];
  onClose: () => void;
  onUpdated: (doc: Doc) => void;
}) {
  const initial = useMemo(() => aclFormFromDocument(doc), [doc]);
  const [visibility, setVisibility] = useState<"public" | "restricted">(initial.visibility);
  const [selectedDepartments, setSelectedDepartments] = useState<string[]>(initial.departments);
  const [selectedRoles, setSelectedRoles] = useState<string[]>(initial.roles);
  const [selectedUsers, setSelectedUsers] = useState<string[]>(initial.userIds);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    if (
      visibility === "restricted" &&
      selectedDepartments.length + selectedRoles.length + selectedUsers.length === 0
    ) {
      setError("Выберите хотя бы один отдел, роль или сотрудника — иначе документ останется только у владельца и администратора");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const updated = await apiPatch<Doc>(`/api/documents/${doc.id}/access`, {
        visibility,
        departments: visibility === "restricted" ? selectedDepartments : [],
        roles: visibility === "restricted" ? selectedRoles : [],
        user_ids: visibility === "restricted" ? selectedUsers : [],
      });
      onUpdated(updated);
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      title="Права доступа к документу"
      subtitle={doc.title}
      width={640}
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={busy}>
            Отмена
          </button>
          <button type="button" className="btn btn-primary" onClick={() => void submit()} disabled={busy}>
            {busy ? <Spinner size={15} /> : <FolderLock size={15} />} Сохранить доступ
          </button>
        </>
      }
    >
      <div className="form-stack">
        <div className="field">
          <span className="field-label">Режим доступа</span>
          <div className="segmented" style={{ alignSelf: "flex-start" }}>
            <button
              type="button"
              className={visibility === "public" ? "active" : ""}
              onClick={() => setVisibility("public")}
            >
              <Globe2 size={12} style={{ verticalAlign: -2, marginRight: 4 }} /> Общий доступ
            </button>
            <button
              type="button"
              className={visibility === "restricted" ? "active" : ""}
              onClick={() => setVisibility("restricted")}
            >
              <Lock size={12} style={{ verticalAlign: -2, marginRight: 4 }} /> Ограниченный доступ
            </button>
          </div>
          <span className="hint">
            {visibility === "public"
              ? "Документ увидят все активные сотрудники."
              : "Доступ получат только выбранные отделы, роли, сотрудники, а также владелец и администратор."}
          </span>
        </div>

        {visibility === "restricted" && (
          <div className="card card-pad" style={{ background: "var(--bg-soft)", display: "flex", flexDirection: "column", gap: 14 }}>
            <div className="field">
              <span className="field-label">Отделы</span>
              <div className="checkbox-grid">
                {departments.map((department) => {
                  const checked = selectedDepartments.includes(department.code);
                  return (
                    <label key={department.code} className={`check-pill ${checked ? "checked" : ""}`}>
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => setSelectedDepartments((current) => toggleValue(current, department.code))}
                      />
                      {department.label}
                    </label>
                  );
                })}
              </div>
            </div>
            <div className="field">
              <span className="field-label">Роли</span>
              <div className="checkbox-grid">
                {roleEntries.map(([code, label]) => {
                  const checked = selectedRoles.includes(code);
                  return (
                    <label key={code} className={`check-pill ${checked ? "checked" : ""}`}>
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => setSelectedRoles((current) => toggleValue(current, code))}
                      />
                      {label}
                    </label>
                  );
                })}
              </div>
            </div>
            {users.length > 0 && (
              <div className="field">
                <span className="field-label">Отдельные сотрудники</span>
                <div className="checkbox-grid" style={{ maxHeight: 150, overflowY: "auto" }}>
                  {users.map((item) => {
                    const checked = selectedUsers.includes(item.id);
                    return (
                      <label key={item.id} className={`check-pill ${checked ? "checked" : ""}`}>
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => setSelectedUsers((current) => toggleValue(current, item.id))}
                        />
                        {item.full_name}
                        {item.is_active === false ? " (отключён)" : ""}
                      </label>
                    );
                  })}
                </div>
              </div>
            )}
            {users.length === 0 && (
              <span className="hint">
                Выбор отдельных сотрудников доступен администратору. Руководитель может настроить доступ по отделам и ролям.
              </span>
            )}
          </div>
        )}

        {error && <div className="login-error">{error}</div>}
      </div>
    </Modal>
  );
}

/* ── Просмотр фрагментов ────────────────────────────────────────────────── */

function ChunksModal({ doc, onClose }: { doc: Doc; onClose: () => void }) {
  const [chunks, setChunks] = useState<ChunkOut[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    setLoading(true);
    apiGet<ChunkOut[]>(`/api/documents/${doc.id}/chunks`)
      .then((data) => {
        if (mounted.current) setChunks(data);
      })
      .catch((err) => {
        if (mounted.current) setError(formatApiError(err));
      })
      .finally(() => {
        if (mounted.current) setLoading(false);
      });
    return () => {
      mounted.current = false;
    };
  }, [doc.id]);

  return (
    <Modal
      title="Фрагменты документа"
      subtitle={`${doc.title} · ${chunks.length || doc.chunk_count} фрагмент(ов) в векторном индексе`}
      width={800}
      onClose={onClose}
      footer={
        <button type="button" className="btn btn-secondary" onClick={onClose}>
          Закрыть
        </button>
      }
    >
      {loading ? (
        <PageLoader label="Загружаем фрагменты…" />
      ) : error ? (
        <ErrorBanner message={error} />
      ) : chunks.length === 0 ? (
        <EmptyState
          icon={<HardDrive size={24} />}
          title="Фрагментов пока нет"
          text="Документ ещё не проиндексирован или обработка завершилась ошибкой."
        />
      ) : (
        <div>
          {chunks.map((chunk) => (
            <div className="chunk-card" key={chunk.id}>
              <div className="chunk-head">
                <Badge tone="brand">Фрагмент {chunk.chunk_index + 1}</Badge>
                {chunk.page_number && <span>страница {chunk.page_number}</span>}
                {chunk.section_title && <span>раздел «{chunk.section_title}»</span>}
                <span>{chunk.char_count} символов</span>
              </div>
              <div className="chunk-text">{chunk.content}</div>
            </div>
          ))}
        </div>
      )}
    </Modal>
  );
}
