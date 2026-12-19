import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  Building2,
  CheckCircle2,
  KeyRound,
  Pencil,
  Plus,
  Search,
  ShieldCheck,
  UserCheck,
  UserCog,
  UserPlus,
  Users as UsersIcon,
  UserX,
} from "lucide-react";
import { apiGet, apiPatch, apiPost, formatApiError } from "../api";
import type { Department, Role, User } from "../types";
import { departmentLabel, formatDate, initials, roleLabel } from "../utils";
import { Badge, EmptyState, ErrorBanner, Modal, PageLoader, Spinner, useToast } from "../ui";

interface UsersPageProps {
  currentUser: User;
  departments: Department[];
  roles: Record<string, string>;
}

const ROLE_TONE: Record<string, "violet" | "brand" | "teal" | "neutral"> = {
  admin: "violet",
  manager: "brand",
  employee: "teal",
};

interface UserFormState {
  full_name: string;
  email: string;
  password: string;
  role: Role;
  department: string;
  is_active: boolean;
}

const EMPTY_FORM: UserFormState = {
  full_name: "",
  email: "",
  password: "",
  role: "employee",
  department: "sales",
  is_active: true,
};

function validateEmail(value: string): boolean {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value.trim());
}

export default function UsersPage({ currentUser, departments, roles }: UsersPageProps) {
  const toast = useToast();
  const [users, setUsers] = useState<User[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [roleFilter, setRoleFilter] = useState("");
  const [departmentFilter, setDepartmentFilter] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);

  const [modalMode, setModalMode] = useState<"create" | "edit" | null>(null);
  const [editing, setEditing] = useState<User | null>(null);

  const loadUsers = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      const data = await apiGet<User[]>("/api/admin/users");
      setUsers(data);
      setError(null);
    } catch (err) {
      if (!silent) setError(formatApiError(err));
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadUsers();
  }, [loadUsers]);

  const filtered = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return users.filter((user) => {
      if (roleFilter && user.role !== roleFilter) return false;
      if (departmentFilter && user.department !== departmentFilter) return false;
      if (needle) {
        const haystack = `${user.full_name} ${user.email}`.toLowerCase();
        if (!haystack.includes(needle)) return false;
      }
      return true;
    });
  }, [users, search, roleFilter, departmentFilter]);

  const stats = useMemo(
    () => ({
      total: users.length,
      active: users.filter((user) => user.is_active !== false).length,
      admins: users.filter((user) => user.role === "admin").length,
      managers: users.filter((user) => user.role === "manager").length,
      employees: users.filter((user) => user.role === "employee").length,
    }),
    [users],
  );

  const toggleActive = async (user: User) => {
    const nextActive = user.is_active === false;
    if (!nextActive && !window.confirm(`Отключить учётную запись «${user.full_name}»? Сотрудник не сможет войти в систему.`)) {
      return;
    }
    setBusyId(user.id);
    try {
      const updated = await apiPatch<User>(`/api/admin/users/${user.id}`, { is_active: nextActive });
      setUsers((current) => current.map((item) => (item.id === user.id ? updated : item)));
      toast.success(nextActive ? "Учётная запись включена" : "Учётная запись отключена");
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
          <h1>Пользователи</h1>
          <p>
            Учётные записи сотрудников, роли и подразделения. Роль определяет доступ к управлению документами и
            разделам аналитики, подразделение — к документам с ограниченным доступом.
          </p>
        </div>
        <div className="page-actions">
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => {
              setEditing(null);
              setModalMode("create");
            }}
          >
            <UserPlus size={16} /> Добавить сотрудника
          </button>
        </div>
      </div>

      <div className="stats-row" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))" }}>
        <div className="stat-card">
          <span className="stat-icon">
            <UsersIcon size={19} />
          </span>
          <div>
            <div className="stat-value">{stats.total}</div>
            <div className="stat-label">Всего учётных записей</div>
          </div>
        </div>
        <div className="stat-card">
          <span className="stat-icon teal">
            <UserCheck size={19} />
          </span>
          <div>
            <div className="stat-value">{stats.active}</div>
            <div className="stat-label">Активных сотрудников</div>
          </div>
        </div>
        <div className="stat-card">
          <span className="stat-icon violet">
            <ShieldCheck size={19} />
          </span>
          <div>
            <div className="stat-value">{stats.admins}</div>
            <div className="stat-label">Администраторов</div>
          </div>
        </div>
        <div className="stat-card">
          <span className="stat-icon">
            <UserCog size={19} />
          </span>
          <div>
            <div className="stat-value">
              {stats.managers} <small style={{ fontSize: 12, color: "var(--muted)", fontWeight: 600 }}>/ {stats.employees}</small>
            </div>
            <div className="stat-label">Руководителей / сотрудников</div>
          </div>
        </div>
      </div>

      <div className="filters">
        <div className="field grow">
          <label htmlFor="users-search">Поиск по имени и email</label>
          <div className="input-icon-wrap" style={{ position: "relative" }}>
            <Search
              size={15}
              style={{ position: "absolute", left: 12, top: "50%", transform: "translateY(-50%)", color: "var(--muted-2)" }}
            />
            <input
              id="users-search"
              className="input"
              style={{ paddingLeft: 34 }}
              placeholder="Например: Анна или hr@company.ru"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          </div>
        </div>
        <div className="field">
          <label htmlFor="users-role">Роль</label>
          <select id="users-role" className="select" value={roleFilter} onChange={(event) => setRoleFilter(event.target.value)}>
            <option value="">Все роли</option>
            {Object.entries(roles).map(([code, label]) => (
              <option key={code} value={code}>
                {label}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="users-department">Подразделение</label>
          <select
            id="users-department"
            className="select"
            value={departmentFilter}
            onChange={(event) => setDepartmentFilter(event.target.value)}
          >
            <option value="">Все подразделения</option>
            {departments.map((department) => (
              <option key={department.code} value={department.code}>
                {department.label}
              </option>
            ))}
          </select>
        </div>
      </div>

      {error && <ErrorBanner message={error} onRetry={() => void loadUsers()} />}

      {loading ? (
        <PageLoader label="Загружаем пользователей…" />
      ) : filtered.length === 0 ? (
        <div className="card">
          <EmptyState
            icon={<UsersIcon size={26} />}
            title={users.length === 0 ? "Пользователей пока нет" : "Ничего не найдено"}
            text={
              users.length === 0
                ? "Добавьте первого сотрудника, чтобы он мог войти в систему."
                : "Попробуйте изменить поисковый запрос или сбросить фильтры."
            }
          />
        </div>
      ) : (
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Сотрудник</th>
                <th>Роль</th>
                <th>Подразделение</th>
                <th>Статус</th>
                <th>Создан</th>
                <th style={{ textAlign: "right" }}>Действия</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((user) => {
                const isSelf = user.id === currentUser.id;
                const active = user.is_active !== false;
                const busy = busyId === user.id;
                return (
                  <tr key={user.id}>
                    <td>
                      <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                        <span className="avatar light">{initials(user.full_name)}</span>
                        <div style={{ minWidth: 0 }}>
                          <div className="cell-main">
                            {user.full_name}{" "}
                            {isSelf && (
                              <Badge tone="neutral" dot>
                                Это вы
                              </Badge>
                            )}
                          </div>
                          <div className="cell-sub">{user.email}</div>
                        </div>
                      </div>
                    </td>
                    <td>
                      <Badge tone={ROLE_TONE[user.role] ?? "neutral"}>{roleLabel(user.role, roles)}</Badge>
                    </td>
                    <td>
                      <Badge tone="neutral">
                        <Building2 size={11} /> {departmentLabel(user.department, departments)}
                      </Badge>
                    </td>
                    <td>
                      {active ? (
                        <Badge tone="success" dot>
                          Активен
                        </Badge>
                      ) : (
                        <Badge tone="danger" dot>
                          Отключён
                        </Badge>
                      )}
                    </td>
                    <td className="nowrap">
                      <span className="hint">{formatDate(user.created_at)}</span>
                    </td>
                    <td>
                      <div style={{ display: "flex", justifyContent: "flex-end", gap: 6 }}>
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          onClick={() => {
                            setEditing(user);
                            setModalMode("edit");
                          }}
                        >
                          <Pencil size={13} /> Изменить
                        </button>
                        <button
                          type="button"
                          className={`btn btn-sm ${active ? "btn-danger" : "btn-secondary"}`}
                          disabled={busy || isSelf}
                          title={isSelf ? "Нельзя отключить собственную учётную запись" : undefined}
                          onClick={() => void toggleActive(user)}
                        >
                          {busy ? <Spinner size={13} /> : active ? <UserX size={13} /> : <CheckCircle2 size={13} />}
                          {active ? "Отключить" : "Включить"}
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <div className="pagination">
        <span>
          Показано {filtered.length} из {users.length} сотрудников
        </span>
      </div>

      {modalMode && (
        <UserModal
          mode={modalMode}
          user={editing}
          currentUser={currentUser}
          departments={departments}
          roles={roles}
          onClose={() => setModalMode(null)}
          onSaved={(saved, mode) => {
            setUsers((current) =>
              mode === "create" ? [...current, saved] : current.map((item) => (item.id === saved.id ? saved : item)),
            );
            setModalMode(null);
            toast.success(mode === "create" ? `Сотрудник «${saved.full_name}» добавлен` : "Данные сотрудника обновлены");
          }}
        />
      )}
    </div>
  );
}

function UserModal({
  mode,
  user,
  currentUser,
  departments,
  roles,
  onClose,
  onSaved,
}: {
  mode: "create" | "edit";
  user: User | null;
  currentUser: User;
  departments: Department[];
  roles: Record<string, string>;
  onClose: () => void;
  onSaved: (user: User, mode: "create" | "edit") => void;
}) {
  const isSelf = mode === "edit" && user?.id === currentUser.id;
  const [form, setForm] = useState<UserFormState>(() =>
    mode === "edit" && user
      ? {
          full_name: user.full_name,
          email: user.email,
          password: "",
          role: (user.role as Role) ?? "employee",
          department: user.department,
          is_active: user.is_active !== false,
        }
      : { ...EMPTY_FORM, department: departments[0]?.code ?? "sales" },
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const patch = <K extends keyof UserFormState>(key: K, value: UserFormState[K]) => {
    setForm((current) => ({ ...current, [key]: value }));
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const fullName = form.full_name.trim();
    if (fullName.length < 2) {
      setError("Укажите ФИО сотрудника (не менее 2 символов)");
      return;
    }
    if (mode === "create" && !validateEmail(form.email)) {
      setError("Укажите корректный рабочий email, например name@company.ru");
      return;
    }
    if (mode === "create" && form.password.length < 8) {
      setError("Пароль должен содержать не менее 8 символов");
      return;
    }
    if (mode === "edit" && form.password && form.password.length < 8) {
      setError("Новый пароль должен содержать не менее 8 символов");
      return;
    }

    setBusy(true);
    setError(null);
    try {
      let saved: User;
      if (mode === "create") {
        saved = await apiPost<User>("/api/admin/users", {
          full_name: fullName,
          email: form.email.trim().toLowerCase(),
          password: form.password,
          role: form.role,
          department: form.department,
          is_active: form.is_active,
        });
      } else if (user) {
        const payload: Record<string, unknown> = {
          full_name: fullName,
          role: form.role,
          department: form.department,
          is_active: form.is_active,
        };
        if (form.password) payload.password = form.password;
        saved = await apiPatch<User>(`/api/admin/users/${user.id}`, payload);
      } else {
        throw new Error("Пользователь не выбран");
      }
      onSaved(saved, mode);
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      title={mode === "create" ? "Новый сотрудник" : "Редактирование сотрудника"}
      subtitle={
        mode === "create"
          ? "Сотрудник сможет войти в систему с указанным email и паролем."
          : user?.email
      }
      width={600}
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={busy}>
            Отмена
          </button>
          <button type="submit" form="user-form" className="btn btn-primary" disabled={busy}>
            {busy ? <Spinner size={15} /> : mode === "create" ? <UserPlus size={15} /> : <CheckCircle2 size={15} />}
            {mode === "create" ? "Создать сотрудника" : "Сохранить изменения"}
          </button>
        </>
      }
    >
      <form id="user-form" className="form-stack" onSubmit={submit}>
        {error && <div className="login-error">{error}</div>}
        <div className="field">
          <label htmlFor="user-fullname">ФИО</label>
          <input
            id="user-fullname"
            className="input"
            value={form.full_name}
            onChange={(event) => patch("full_name", event.target.value)}
            placeholder="Например: Иван Петров"
            maxLength={200}
            autoFocus
          />
        </div>

        <div className="form-row">
          <div className="field">
            <label htmlFor="user-email">Рабочий email</label>
            <input
              id="user-email"
              className="input"
              type="email"
              value={form.email}
              onChange={(event) => patch("email", event.target.value)}
              placeholder="name@company.ru"
              disabled={mode === "edit"}
              autoComplete="off"
            />
          </div>
          <div className="field">
            <label htmlFor="user-password">{mode === "create" ? "Пароль" : "Новый пароль (необязательно)"}</label>
            <div style={{ position: "relative" }}>
              <KeyRound
                size={15}
                style={{ position: "absolute", left: 12, top: "50%", transform: "translateY(-50%)", color: "var(--muted-2)" }}
              />
              <input
                id="user-password"
                className="input"
                style={{ paddingLeft: 34 }}
                type="password"
                value={form.password}
                onChange={(event) => patch("password", event.target.value)}
                placeholder={mode === "create" ? "Не менее 8 символов" : "Оставьте пустым, чтобы не менять"}
                autoComplete="new-password"
              />
            </div>
          </div>
        </div>

        <div className="form-row">
          <div className="field">
            <label htmlFor="user-role">Роль</label>
            <select
              id="user-role"
              className="select"
              value={form.role}
              onChange={(event) => patch("role", event.target.value as Role)}
              disabled={isSelf}
            >
              {Object.entries(roles).map(([code, label]) => (
                <option key={code} value={code}>
                  {label}
                </option>
              ))}
            </select>
            <span className="hint">
              {form.role === "admin"
                ? "Полный доступ: документы, журнал, пользователи, оценка качества."
                : form.role === "manager"
                  ? "Может загружать документы, управлять их доступом и видеть журнал своих запросов."
                  : "Задаёт вопросы, ищет по доступным документам и оставляет обратную связь."}
            </span>
          </div>
          <div className="field">
            <label htmlFor="user-department">Подразделение</label>
            <select
              id="user-department"
              className="select"
              value={form.department}
              onChange={(event) => patch("department", event.target.value)}
            >
              {departments.map((department) => (
                <option key={department.code} value={department.code}>
                  {department.label}
                </option>
              ))}
            </select>
            <span className="hint">Определяет доступ к документам отдела с ограниченным доступом.</span>
          </div>
        </div>

        <label className={`check-pill ${form.is_active ? "checked" : ""}`} style={{ alignSelf: "flex-start" }}>
          <input
            type="checkbox"
            checked={form.is_active}
            disabled={isSelf}
            onChange={(event) => patch("is_active", event.target.checked)}
          />
          <Plus size={12} style={{ display: "none" }} />
          Учётная запись активна
        </label>
        {isSelf && (
          <span className="hint">
            Нельзя отключить собственную учётную запись или снять с себя роль администратора.
          </span>
        )}
      </form>
    </Modal>
  );
}
