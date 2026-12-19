import { useCallback, useEffect, useMemo, useState } from "react";
import { AnimatePresence, MotionConfig, motion } from "motion/react";
import {
  BarChart3,
  Compass,
  FileText,
  LogOut,
  MessageSquareText,
  Search,
  ScrollText,
  Users,
} from "lucide-react";
import { apiGet, clearSession, getStoredUser, getToken, setSession } from "./api";
import type { Health, Meta, User } from "./types";
import { departmentLabel, initials, roleLabel } from "./utils";
import { ToastProvider, useToast } from "./ui";
import LoginPage from "./pages/LoginPage";
import ChatPage from "./pages/ChatPage";
import SearchPage from "./pages/SearchPage";
import DocumentsPage from "./pages/DocumentsPage";
import QualityPage from "./pages/QualityPage";
import LogsPage from "./pages/LogsPage";
import UsersPage from "./pages/UsersPage";

type PageKey = "chat" | "search" | "documents" | "quality" | "logs" | "users";

const PAGE_META: Record<PageKey, { label: string; title: string; adminOnly: boolean }> = {
  chat: { label: "Чат", title: "ИИ-ассистент", adminOnly: false },
  search: { label: "Поиск", title: "Поиск по базе знаний", adminOnly: false },
  documents: { label: "Документы", title: "База знаний", adminOnly: false },
  quality: { label: "Качество", title: "Оценка качества ответов", adminOnly: true },
  logs: { label: "Журнал", title: "Журнал запросов", adminOnly: true },
  users: { label: "Пользователи", title: "Управление пользователями", adminOnly: true },
};

function pageFromHash(): PageKey {
  const raw = window.location.hash.replace(/^#\/?/, "").split("?")[0];
  return raw in PAGE_META ? (raw as PageKey) : "chat";
}

function AppInner() {
  const toast = useToast();
  const [token, setToken] = useState<string | null>(() => getToken());
  const [user, setUser] = useState<User | null>(() => getStoredUser<User>());
  const [meta, setMeta] = useState<Meta | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [page, setPage] = useState<PageKey>(() => pageFromHash());
  const [checking, setChecking] = useState(Boolean(getToken()));

  const loadPublic = useCallback(async () => {
    try {
      const [metaData, healthData] = await Promise.all([
        apiGet<Meta>("/api/meta"),
        apiGet<Health>("/api/health").catch(() => null),
      ]);
      setMeta(metaData);
      if (healthData) setHealth(healthData);
    } catch {
      /* Метрика не критична для входа */
    }
  }, []);

  useEffect(() => {
    void loadPublic();
    const timer = window.setInterval(() => {
      apiGet<Health>("/api/health")
        .then(setHealth)
        .catch(() => undefined);
    }, 60_000);
    return () => window.clearInterval(timer);
  }, [loadPublic]);

  useEffect(() => {
    if (!token) {
      setChecking(false);
      return;
    }
    let cancelled = false;
    apiGet<User>("/api/auth/me")
      .then((freshUser) => {
        if (cancelled) return;
        setUser(freshUser);
        setSession(token, freshUser);
      })
      .catch(() => {
        if (cancelled) return;
        clearSession();
        setToken(null);
        setUser(null);
      })
      .finally(() => {
        if (!cancelled) setChecking(false);
      });
    return () => {
      cancelled = true;
    };
  }, [token]);

  const logout = useCallback(
    (silent = false) => {
      clearSession();
      setToken(null);
      setUser(null);
      setPage("chat");
      window.location.hash = "#/chat";
      if (!silent) toast.info("Вы вышли из системы");
    },
    [toast],
  );

  useEffect(() => {
    const onUnauthorized = () => logout(true);
    window.addEventListener("orientir:unauthorized", onUnauthorized);
    return () => window.removeEventListener("orientir:unauthorized", onUnauthorized);
  }, [logout]);

  useEffect(() => {
    const onHash = () => setPage(pageFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const isAdmin = user?.role === "admin";

  useEffect(() => {
    if (!user) return;
    if (PAGE_META[page].adminOnly && !isAdmin) {
      window.location.hash = "#/chat";
      setPage("chat");
    }
  }, [page, isAdmin, user]);

  const navigate = (next: PageKey) => {
    window.location.hash = `#/${next}`;
    setPage(next);
  };

  const handleLogin = (newToken: string, loggedUser: User) => {
    setSession(newToken, loggedUser);
    setToken(newToken);
    setUser(loggedUser);
    window.location.hash = "#/chat";
    setPage("chat");
  };

  const currentMeta = PAGE_META[page];
  const navItems = useMemo(() => {
    const base: { key: PageKey; icon: typeof MessageSquareText }[] = [
      { key: "chat", icon: MessageSquareText },
      { key: "search", icon: Search },
      { key: "documents", icon: FileText },
    ];
    if (!isAdmin) return base;
    return [
      ...base,
      { key: "quality" as PageKey, icon: BarChart3 },
      { key: "logs" as PageKey, icon: ScrollText },
      { key: "users" as PageKey, icon: Users },
    ];
  }, [isAdmin]);

  if (checking) {
    return (
      <div className="page-loader" style={{ minHeight: "100vh" }}>
        <Compass size={30} className="spin" />
        <span>Проверяем сессию…</span>
      </div>
    );
  }

  if (!token || !user) {
    return <LoginPage meta={meta} health={health} onLogin={handleLogin} />;
  }

  const renderPage = () => {
    switch (page) {
      case "chat":
        return <ChatPage user={user} meta={meta} />;
      case "search":
        return <SearchPage meta={meta} />;
      case "documents":
        return <DocumentsPage user={user} meta={meta} />;
      case "quality":
        return isAdmin ? <QualityPage /> : null;
      case "logs":
        return isAdmin ? <LogsPage /> : null;
      case "users":
        return isAdmin ? <UsersPage currentUser={user} departments={meta?.departments ?? []} roles={meta?.roles ?? {}} /> : null;
      default:
        return null;
    }
  };

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <div className="brand-mark">
            <Compass size={23} strokeWidth={2.2} />
          </div>
          <div>
            <div className="brand-name">Ориентир</div>
            <div className="brand-tag">Корпоративный ИИ-ассистент</div>
          </div>
        </div>

        <div className="nav-group">
          <div className="nav-label">Рабочее пространство</div>
          {navItems.slice(0, 3).map((item) => {
            const Icon = item.icon;
            return (
              <button
                type="button"
                key={item.key}
                className={`nav-item ${page === item.key ? "active" : ""}`}
                onClick={() => navigate(item.key)}
                title={PAGE_META[item.key].label}
              >
                {page === item.key && (
                  <motion.span
                    layoutId="nav-active"
                    className="nav-active-bg"
                    transition={{ type: "spring", stiffness: 520, damping: 42 }}
                  />
                )}
                <Icon size={17} />
                <span className="nav-text-long">{PAGE_META[item.key].label}</span>
              </button>
            );
          })}
        </div>

        {isAdmin && (
          <div className="nav-group">
            <div className="nav-label">Аналитика и управление</div>
            {navItems.slice(3).map((item) => {
              const Icon = item.icon;
              return (
                <button
                  type="button"
                  key={item.key}
                  className={`nav-item ${page === item.key ? "active" : ""}`}
                  onClick={() => navigate(item.key)}
                  title={PAGE_META[item.key].label}
                >
                  {page === item.key && (
                    <motion.span
                      layoutId="nav-active"
                      className="nav-active-bg"
                      transition={{ type: "spring", stiffness: 520, damping: 42 }}
                    />
                  )}
                  <Icon size={17} />
                  <span className="nav-text-long">{PAGE_META[item.key].label}</span>
                </button>
              );
            })}
          </div>
        )}

        <div className="sidebar-spacer" />

        <div className="sidebar-foot">
          <div className="user-card">
            <span className="avatar">{initials(user.full_name)}</span>
            <div className="user-meta">
              <div className="user-name">{user.full_name}</div>
              <div className="user-role">
                {roleLabel(user.role, meta?.roles)} · {departmentLabel(user.department, meta?.departments ?? [])}
              </div>
            </div>
          </div>
          <button
            type="button"
            className="sidebar-logout"
            onClick={() => logout()}
            aria-label="Выйти из системы"
            title="Выйти из системы"
          >
            <LogOut size={15} />
            <span>Выйти из системы</span>
          </button>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div className="topbar-title">
            <h2>{currentMeta.title}</h2>
          </div>
          <div className="topbar-right">
            <span
              className={`health-pill ${health?.status === "degraded" ? "degraded" : ""}`}
              title={health?.detail ?? (health ? "PostgreSQL и Ollama доступны" : "Проверка сервисов")}
            >
              <span className="dot" />
              {health ? (health.status === "ok" ? "Сервисы в норме" : "Ограниченный режим") : "Проверка…"}
            </span>
            <div className="topbar-user" title={`${user.full_name} · ${user.email}`}>
              <span className="avatar">{initials(user.full_name)}</span>
              <span>{user.full_name}</span>
            </div>
          </div>
        </header>

        <AnimatePresence mode="wait">
          <motion.main
            key={page}
            className="content"
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.18, ease: [0.2, 0, 0, 1] }}
          >
            {renderPage()}
          </motion.main>
        </AnimatePresence>
      </div>
    </div>
  );
}

export default function App() {
  return (
    <MotionConfig reducedMotion="user">
      <ToastProvider>
        <AppInner />
      </ToastProvider>
    </MotionConfig>
  );
}
