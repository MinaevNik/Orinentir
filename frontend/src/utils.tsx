import type { ReactNode } from "react";

export function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  if (words.length === 0) return "?";
  if (words.length === 1) return words[0].slice(0, 2).toUpperCase();
  return (words[0][0] + words[1][0]).toUpperCase();
}

export function formatDate(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat("ru-RU", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

export function formatTime(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat("ru-RU", { hour: "2-digit", minute: "2-digit" }).format(date);
}

export function formatShortDate(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  const now = new Date();
  const sameDay =
    date.getFullYear() === now.getFullYear() && date.getMonth() === now.getMonth() && date.getDate() === now.getDate();
  if (sameDay) {
    return new Intl.DateTimeFormat("ru-RU", { hour: "2-digit", minute: "2-digit" }).format(date);
  }
  return new Intl.DateTimeFormat("ru-RU", { day: "2-digit", month: "short" }).format(date);
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 Б";
  const units = ["Б", "КБ", "МБ", "ГБ"];
  const exponent = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  const value = bytes / 1024 ** exponent;
  return `${value.toLocaleString("ru-RU", { maximumFractionDigits: exponent === 0 ? 0 : 1 })} ${units[exponent]}`;
}

export function formatNumber(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return value.toLocaleString("ru-RU", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export function formatPercent(value: number | null | undefined, fractionDigits = 0): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const percent = value <= 1 ? value * 100 : value;
  return `${percent.toLocaleString("ru-RU", { maximumFractionDigits: fractionDigits })}%`;
}

export function roleLabel(role: string | null | undefined, roles?: Record<string, string>): string {
  if (!role) return "—";
  if (roles && roles[role]) return roles[role];
  return { admin: "Администратор", manager: "Руководитель", employee: "Сотрудник" }[role] ?? role;
}

export function departmentLabel(code: string | null | undefined, departments: { code: string; label: string }[]): string {
  if (!code) return "—";
  return departments.find((item) => item.code === code)?.label ?? code;
}

export function aclSubjectLabel(type: string, value: string, departments: { code: string; label: string }[], users?: { id: string; full_name: string }[]): string {
  if (type === "department") {
    const found = departments.find((item) => item.code === value);
    return found ? `Отдел: ${found.label}` : `Отдел: ${value}`;
  }
  if (type === "role") {
    return `Роль: ${{ admin: "Администратор", manager: "Руководитель", employee: "Сотрудник" }[value] ?? value}`;
  }
  if (type === "user") {
    const found = users?.find((user) => user.id === value);
    return `Сотрудник: ${found?.full_name ?? value}`;
  }
  return `${type}: ${value}`;
}

export function statusLabel(status: string): string {
  return (
    {
      uploaded: "В очереди",
      processing: "Индексация…",
      ready: "Готов",
      failed: "Ошибка",
      success: "Успешно",
      no_context: "Нет данных",
      error: "Ошибка",
      running: "Выполняется",
      completed: "Завершено",
    }[status] ?? status
  );
}

export function queryStatusLabel(status: string): string {
  return { success: "Успешно", no_context: "Нет контекста", error: "Ошибка" }[status] ?? status;
}

export function kindLabel(kind: string): string {
  return { rag: "RAG-чат", search: "Поиск" }[kind] ?? kind;
}

export function clientLabel(client: string): string {
  return (
    {
      web: "Веб-интерфейс",
      mcp: "MCP-сервер",
      api: "API",
      evaluation: "Оценка качества",
      smoke: "Проверка",
    }[client] ?? client
  );
}

export function fileLabel(ext: string): string {
  return ext.replace(".", "").toUpperCase() || "FILE";
}

const CITATION_GROUP = /\[(\d+(?:\s*,\s*\d+)*)\]/g;

function renderInline(text: string, onCitation?: (index: number) => void, keyPrefix = ""): ReactNode[] {
  const nodes: ReactNode[] = [];
  const pattern = /\*\*([^*]+)\*\*|`([^`]+)`|\[(\d+(?:\s*,\s*\d+)*)\]/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let key = 0;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }
    if (match[1] !== undefined) {
      nodes.push(<strong key={`${keyPrefix}b${key++}`}>{match[1]}</strong>);
    } else if (match[2] !== undefined) {
      nodes.push(
        <code className="inline-code" key={`${keyPrefix}c${key++}`}>
          {match[2]}
        </code>,
      );
    } else if (match[3] !== undefined) {
      const numbers = match[3].split(",").map((part) => Number.parseInt(part.trim(), 10));
      nodes.push(
        <span className="citation-group" key={`${keyPrefix}cit${key++}`}>
          {numbers.map((number) => (
            <button
              type="button"
              className="citation-chip"
              key={number}
              title={`Перейти к источнику ${number}`}
              onClick={() => onCitation?.(number)}
            >
              {number}
            </button>
          ))}
        </span>,
      );
    }
    lastIndex = match.index + match[0].length;
  }
  if (lastIndex < text.length) nodes.push(text.slice(lastIndex));
  return nodes;
}

/** Простой безопасный рендер Markdown-подобного текста ответа без dangerouslySetInnerHTML. */
export function renderRichText(text: string, onCitation?: (index: number) => void): ReactNode {
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  let list: { ordered: boolean; items: string[] } | null = null;
  let paragraph: string[] = [];

  const flushParagraph = () => {
    if (paragraph.length === 0) return;
    const joined = paragraph.join(" ");
    blocks.push(
      <p key={`p${blocks.length}`}>{renderInline(joined, onCitation, `p${blocks.length}-`)}</p>,
    );
    paragraph = [];
  };
  const flushList = () => {
    if (!list) return;
    const items = list.items.map((item, index) => (
      <li key={index}>{renderInline(item, onCitation, `l${blocks.length}-${index}-`)}</li>
    ));
    blocks.push(
      list.ordered ? (
        <ol key={`ol${blocks.length}`}>{items}</ol>
      ) : (
        <ul key={`ul${blocks.length}`}>{items}</ul>
      ),
    );
    list = null;
  };

  for (const rawLine of lines) {
    const line = rawLine.trimEnd();
    const trimmed = line.trim();
    if (!trimmed) {
      flushParagraph();
      flushList();
      continue;
    }
    const heading = /^(#{1,4})\s+(.*)$/.exec(trimmed);
    if (heading) {
      flushParagraph();
      flushList();
      blocks.push(
        <h4 key={`h${blocks.length}`} className="answer-heading">
          {renderInline(heading[2], onCitation, `h${blocks.length}-`)}
        </h4>,
      );
      continue;
    }
    const bullet = /^[-*•]\s+(.*)$/.exec(trimmed);
    if (bullet) {
      flushParagraph();
      if (!list || list.ordered) {
        flushList();
        list = { ordered: false, items: [] };
      }
      list.items.push(bullet[1]);
      continue;
    }
    const numbered = /^\d+[.)]\s+(.*)$/.exec(trimmed);
    if (numbered) {
      flushParagraph();
      if (!list || !list.ordered) {
        flushList();
        list = { ordered: true, items: [] };
      }
      list.items.push(numbered[1]);
      continue;
    }
    flushList();
    paragraph.push(trimmed);
  }
  flushParagraph();
  flushList();
  return <>{blocks}</>;
}

export function highlightCitationNumbers(text: string): number[] {
  const result = new Set<number>();
  let match: RegExpExecArray | null;
  CITATION_GROUP.lastIndex = 0;
  while ((match = CITATION_GROUP.exec(text)) !== null) {
    for (const part of match[1].split(",")) result.add(Number.parseInt(part.trim(), 10));
  }
  return [...result];
}

export function stripMarkdown(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/`([^`]*)`/g, "$1")
    .replace(/\*\*([^*]+)\*\*/g, "$1")
    .replace(/__([^_]+)__/g, "$1")
    .replace(/(^|\s)[*_]([^*_\n]+)[*_](?=\s|$)/g, "$1$2")
    .replace(/^\s{0,3}#{1,6}\s+/gm, "")
    .replace(/^\s*[-*•]\s+/gm, "")
    .replace(/^\s*\d+[.)]\s+/gm, "")
    .replace(/\s+/g, " ")
    .trim();
}
