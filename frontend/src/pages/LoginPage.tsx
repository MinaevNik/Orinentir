import { useState, type FormEvent } from "react";
import {
  ArrowRight,
  Compass,
  Eye,
  EyeOff,
  Gauge,
  Layers,
  LockKeyhole,
  Mail,
  SearchCheck,
  ShieldCheck,
  Sparkles,
  FileUp,
} from "lucide-react";
import { apiRequest, formatApiError } from "../api";
import type { Health, Meta, TokenResponse, User } from "../types";
import { initials, roleLabel } from "../utils";
import { Spinner, useToast } from "../ui";

interface LoginPageProps {
  meta: Meta | null;
  health: Health | null;
  onLogin: (token: string, user: User) => void;
}

export default function LoginPage({ meta, health, onLogin }: LoginPageProps) {
  const toast = useToast();
  const [email, setEmail] = useState(meta?.demo_mode ? (meta.demo_accounts[0]?.email ?? "") : "");
  const [password, setPassword] = useState(meta?.demo_mode ? (meta.demo_accounts[0]?.password ?? "") : "");
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const submit = async (loginEmail: string, loginPassword: string, marker: string) => {
    if (!loginEmail.trim() || !loginPassword) {
      setError("Введите email и пароль");
      return;
    }
    setLoading(marker);
    setError(null);
    try {
      const result = await apiRequest<TokenResponse>("/api/auth/login", {
        method: "POST",
        auth: false,
        body: { email: loginEmail.trim(), password: loginPassword },
      });
      toast.success(`Добро пожаловать, ${result.user.full_name.split(" ")[0]}!`);
      onLogin(result.access_token, result.user);
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setLoading(null);
    }
  };

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    void submit(email, password, "form");
  };

  const pickDemo = (demoEmail: string, demoPassword: string) => {
    setEmail(demoEmail);
    setPassword(demoPassword);
    setError(null);
    void submit(demoEmail, demoPassword, demoEmail);
  };

  return (
    <div className="login-page">
      <section className="login-visual">
        <div className="login-logo">
          <div className="brand-mark">
            <Compass size={24} strokeWidth={2.2} />
          </div>
          <div>
            <div className="brand-name">Ориентир</div>
            <div className="brand-tag">Корпоративный ИИ-ассистент по базе знаний</div>
          </div>
        </div>

        <div className="login-hero">
          <div className="visual-badge">
            <Sparkles size={14} />
            Локальные модели Ollama · данные не покидают компанию
          </div>
          <h1 className="visual-title">
            Ответы на вопросы <span>со ссылками</span> на первоисточники
          </h1>
          <p className="visual-text">
            Загружайте регламенты и инструкции в PDF, DOCX и TXT — ассистент найдёт нужные фрагменты,
            сформирует ответ и покажет, откуда взяты факты. С учётом прав доступа сотрудника.
          </p>
        </div>

        <div className="feature-list">
          <div className="feature-item">
            <div className="feature-icon">
              <Layers size={17} />
            </div>
            <div>
              <strong>Гибридный поиск</strong>
              <span>pgvector и полнотекстовый поиск PostgreSQL</span>
            </div>
          </div>
          <div className="feature-item">
            <div className="feature-icon">
              <ShieldCheck size={17} />
            </div>
            <div>
              <strong>Доступ по ACL</strong>
              <span>Отделы, роли и владельцы документов</span>
            </div>
          </div>
          <div className="feature-item">
            <div className="feature-icon">
              <Gauge size={17} />
            </div>
            <div>
              <strong>Оценка качества</strong>
              <span>LLM-судья, эталонные вопросы и обратная связь</span>
            </div>
          </div>
          <div className="feature-item">
            <div className="feature-icon">
              <SearchCheck size={17} />
            </div>
            <div>
              <strong>MCP-сервер</strong>
              <span>Поиск по базе знаний из внешних ИИ-клиентов</span>
            </div>
          </div>
        </div>
      </section>

      <section className="login-panel">
        <div className="login-card">
          <h1>Вход в систему</h1>
          <p>Используйте корпоративную учётную запись или один из демонстрационных профилей.</p>

          <form className="login-form" onSubmit={onSubmit}>
            <div className="field">
              <label htmlFor="login-email">Рабочий email</label>
              <div className="input-icon-wrap">
                <Mail size={17} />
                <input
                  id="login-email"
                  className="input"
                  type="email"
                  autoComplete="username"
                  placeholder="name@company.ru"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                />
              </div>
            </div>
            <div className="field">
              <label htmlFor="login-password">Пароль</label>
              <div className="input-icon-wrap">
                <LockKeyhole size={17} />
                <input
                  id="login-password"
                  className="input"
                  style={{ paddingRight: 40 }}
                  type={showPassword ? "text" : "password"}
                  autoComplete="current-password"
                  placeholder="Введите пароль"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                />
                <button
                  type="button"
                  className="icon-btn"
                  style={{ position: "absolute", right: 5, top: "50%", transform: "translateY(-50%)" }}
                  onClick={() => setShowPassword((value) => !value)}
                  aria-label={showPassword ? "Скрыть пароль" : "Показать пароль"}
                >
                  {showPassword ? <EyeOff size={17} /> : <Eye size={17} />}
                </button>
              </div>
            </div>

            {error && <div className="login-error">{error}</div>}

            <button className="btn btn-primary btn-lg" type="submit" disabled={loading !== null}>
              {loading === "form" ? <Spinner size={17} /> : <ArrowRight size={17} />}
              {loading === "form" ? "Проверяем доступ…" : "Войти в систему"}
            </button>
          </form>

          {meta?.demo_mode && meta.demo_accounts.length > 0 && (
            <div className="demo-block">
              <div className="demo-block-head">
                <h3>Демонстрационные профили</h3>
                <span className="hint">Нажмите, чтобы войти</span>
              </div>
              <div className="demo-accounts">
                {meta.demo_accounts.map((account) => (
                  <button
                    type="button"
                    className="demo-account"
                    key={account.email}
                    onClick={() => pickDemo(account.email, account.password)}
                    disabled={loading !== null}
                    title={account.description}
                  >
                    <span className="avatar">
                      {loading === account.email ? <Spinner size={16} /> : initials(account.full_name)}
                    </span>
                    <span style={{ minWidth: 0 }}>
                      <strong>
                        {account.full_name} · {roleLabel(account.role, meta.roles)}
                      </strong>
                      <small>{account.description}</small>
                    </span>
                    <ArrowRight size={16} className="demo-arrow" />
                  </button>
                ))}
              </div>
            </div>
          )}

          {!meta?.demo_mode && (
            <div className="demo-block">
              <div className="hint">
                <FileUp size={13} style={{ verticalAlign: -2, marginRight: 5 }} />
                Демо-профили отключены. Войдите с учётной записью, созданной администратором.
              </div>
            </div>
          )}

          <div className="demo-block" style={{ marginTop: 18, paddingTop: 14 }}>
            <div className="hint" style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
              <span className={`health-pill ${health?.status === "degraded" ? "degraded" : ""}`}>
                <span className="dot" />
                {health ? (health.status === "ok" ? "Сервисы доступны" : "Сервисы работают с ограничениями") : "Проверяем сервисы…"}
              </span>
              {health?.detail && <span>{health.detail}</span>}
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
