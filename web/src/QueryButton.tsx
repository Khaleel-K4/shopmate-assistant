import { useState } from "react";
import { Check, ChevronDown, CodeXml, Copy, LockKeyhole } from "lucide-react";
import { useText, type Data } from "./api";
import { Modal } from "./shared";

// Color common SQL tokens as text nodes. Preserve the original query for copying.
const tokens =
  /(--[^\n]*|\/\*[\s\S]*?\*\/|'(?:''|[^'])*'|"(?:""|[^"])*"|\b(?:select|distinct|as|from|where|group|by|having|order|asc|desc|limit|offset|join|left|inner|right|outer|on|and|or|not|null|is|in|between|like|ilike|with|case|when|then|else|end|union|all|over|partition|interval)\b|\b\w+(?=\()|\b\d+(?:\.\d+)?\b)/gi;

function SqlText({ sql }: { sql: string }) {
  return sql.split(tokens).map((part, i, parts) => {
    if (i % 2 === 0 || part.startsWith('"')) return part;
    const kind = /^(--|\/\*)/.test(part)
      ? "comment"
      : part.startsWith("'")
        ? "string"
        : /^\d/.test(part)
          ? "number"
          : parts[i + 1].startsWith("(")
            ? "function"
            : "keyword";
    return (
      <span className={kind} key={i}>
        {part}
      </span>
    );
  });
}

function QueryDialog({
  data,
  sql,
  close,
}: {
  data: Data;
  sql: string;
  close: () => void;
}) {
  const t = useText();
  const [copy, setCopy] = useState<"idle" | "done" | "failed">("idle");
  const answered = data.status === "answered";
  const count = data.rows.length;
  async function copySql() {
    try {
      await navigator.clipboard.writeText(sql);
      setCopy("done");
    } catch {
      setCopy("failed");
    }
  }
  return (
    <Modal
      title={
        answered
          ? t("SQL query", "استعلام SQL")
          : t("Last SQL draft", "آخر مسودة SQL")
      }
      close={close}
    >
      <div className="queryBody">
        {answered ? (
          <div className="inline queryMeta">
            <span className="inline">
              <LockKeyhole size={14} />
              {t("Read-only", "للقراءة فقط")}
            </span>
            <small>
              {t(
                count === 1 ? "1 row returned" : count + " rows returned",
                "عدد الصفوف المسترجعة " + count,
              )}
            </small>
          </div>
        ) : (
          <span className="badge warn">{t("No result", "لا توجد نتيجة")}</span>
        )}
        <pre dir="ltr" tabIndex={0}>
          <code>
            <SqlText sql={sql} />
          </code>
        </pre>
        {data.errors.length > 0 && (
          <details>
            <summary>
              <ChevronDown size={15} />
              {t("Query errors", "أخطاء الاستعلام")}
            </summary>
            {data.errors.map((error, i) => (
              <p dir="auto" key={i}>
                {error}
              </p>
            ))}
          </details>
        )}
        {copy === "failed" && (
          <small role="alert">
            {t(
              "Copy unavailable. Select the SQL and copy it manually.",
              "تعذر النسخ. حدد الاستعلام وانسخه يدوياً.",
            )}
          </small>
        )}
        <button className="primary" onClick={copySql}>
          {copy === "done" ? <Check size={16} /> : <Copy size={16} />}
          <span aria-live="polite">
            {copy === "done"
              ? t("Copied", "تم النسخ")
              : t("Copy query", "نسخ الاستعلام")}
          </span>
        </button>
      </div>
    </Modal>
  );
}

export default function QueryButton({ data }: { data: Data }) {
  const t = useText();
  const [open, setOpen] = useState(false);
  if (!data.sql) return null;
  const label =
    data.status === "answered"
      ? t("View query", "عرض الاستعلام")
      : t("View SQL draft", "عرض مسودة SQL");
  return (
    <>
      <button
        className="icon queryButton"
        title={label}
        aria-label={label}
        aria-haspopup="dialog"
        onClick={() => setOpen(true)}
      >
        <CodeXml size={18} />
      </button>
      {open && (
        <QueryDialog sql={data.sql} data={data} close={() => setOpen(false)} />
      )}
    </>
  );
}
