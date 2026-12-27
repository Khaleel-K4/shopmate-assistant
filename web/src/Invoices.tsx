import { useState, useContext } from "react";
import {
  ArrowLeft,
  ArrowUpRight,
  ChevronDown,
  FileText,
  Upload,
  Download,
  Search,
  RefreshCw,
  LoaderCircle,
  Check,
} from "lucide-react";
import {
  Locale,
  request,
  useText,
  jod,
  dateLabel,
  type Session,
  type InvoiceResult,
} from "./api";
import { ErrorNotice } from "./shared";

function Status({ item }: { item: InvoiceResult }) {
  const t = useText();
  return item.status === "ok" ? (
    <span className="badge">{t("Checked", "تم التحقق")}</span>
  ) : (
    <span className="badge warn">{t("Needs review", "تحتاج للمراجعة")}</span>
  );
}
function Detail({ item, back }: { item: InvoiceResult; back: () => void }) {
  const t = useText(),
    ar = useContext(Locale);
  const inv = item.invoice;
  const { total, tax, subtotal } = inv;
  const fils = (n: string) => Math.round(Number(n) * 1000);
  const diff =
    total && tax && subtotal ? fils(total) - fils(tax) - fils(subtotal) : null;
  return (
    <>
      <button className="plain back" onClick={back}>
        <ArrowLeft className="forward" size={17} />
        {t("Back to invoices", "العودة إلى الفواتير")}
      </button>
      <div className="review">
        <section>
          <h1 dir="auto">
            {inv.supplier_name || t("Unknown supplier", "مورد غير معروف")}
          </h1>
          <p className="meta">
            {t("Invoice", "فاتورة")} <bdi>#{inv.invoice_number || "—"}</bdi> ·{" "}
            {inv.invoice_date
              ? dateLabel(inv.invoice_date + "T12:00:00", ar)
              : "—"}{" "}
            · JOD
          </p>
          <div className="scrollTable">
            <table>
              <thead>
                <tr>
                  <th>{t("Item", "الصنف")}</th>
                  <th>{t("Qty", "الكمية")}</th>
                  <th>{t("Unit price", "سعر الوحدة")}</th>
                  <th>{t("Amount", "المبلغ")}</th>
                </tr>
              </thead>
              <tbody>
                {inv.line_items.map((row, i) => (
                  <tr key={i}>
                    <td>
                      <bdi>{row.description}</bdi>
                    </td>
                    <td>{row.quantity}</td>
                    <td>{jod(row.unit_price)}</td>
                    <td>{jod(row.line_total)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="totals">
            <div className="pair">
              <span>{t("Subtotal", "المجموع الفرعي")}</span>
              {jod(subtotal)}
            </div>
            <div className="pair">
              <span>{t("Tax", "الضريبة")}</span>
              {jod(tax)}
            </div>
            <hr />
            <div className="between">
              <strong>{t("Printed total", "الإجمالي المطبوع")}</strong>
              <strong>{jod(total)}</strong>
            </div>
          </div>
        </section>
        <aside className="panel">
          <div className={"pad " + (item.status === "ok" ? "mint" : "cream")}>
            <Status item={item} />
            {diff !== null && Math.abs(diff) > 10 && (
              <>
                <h1 dir="ltr">
                  {diff > 0 ? "+" : ""}
                  {jod(String(diff / 1000))} JOD
                </h1>
                <p>
                  {t(
                    "Difference between the printed total and subtotal plus tax.",
                    "الفرق بين الإجمالي المطبوع والمجموع الفرعي شامل الضريبة.",
                  )}
                </p>
              </>
            )}
            {item.reasons.map((r, i) => (
              <p key={i} dir="auto">
                {r.message}
              </p>
            ))}
            {item.status === "ok" && (
              <p>
                {t(
                  "No issues found by the automated checks.",
                  "لم تكشف الفحوصات الآلية عن أي مشكلات.",
                )}
              </p>
            )}
          </div>
          <div className="pad">
            <strong>{t("Total check", "التحقق من الإجمالي")}</strong>
            <div className="pair">
              <span>{t("Printed", "المطبوع")}</span>
              {jod(total)}
            </div>
            {subtotal && tax && (
              <>
                <div className="pair">
                  <span>{t("Calculated", "المحسوب")}</span>
                  {jod(String((fils(subtotal) + fils(tax)) / 1000))}
                </div>
                <hr />
                <details>
                  <summary>
                    {t("Show calculation", "عرض الحساب")}
                    <ChevronDown size={15} />
                  </summary>
                  <p dir="ltr">
                    {jod(subtotal)} + {jod(tax)} ={" "}
                    {jod(String((fils(subtotal) + fils(tax)) / 1000))}
                  </p>
                </details>
              </>
            )}
            <hr />
            <small>
              {t(
                "Original invoice values are preserved.",
                "تم الاحتفاظ بقيم الفاتورة الأصلية.",
              )}
            </small>
            {item.already_uploaded !== undefined && (
              <p className="inline">
                <Check size={15} />
                {item.already_uploaded
                  ? t("Already saved", "محفوظة مسبقاً")
                  : t("Invoice saved", "تم حفظ الفاتورة")}
              </p>
            )}
          </div>
        </aside>
      </div>
    </>
  );
}

export default function Invoices({ session }: { session: Session }) {
  const t = useText();
  const [saved, viewSaved] = useState(false),
    [busy, setBusy] = useState(false);
  const [error, fail] = useState<unknown>(),
    [detail, view] = useState<InvoiceResult>();
  const [list, save] = useState<InvoiceResult[]>([]),
    [query, search] = useState("");
  const [file, select] = useState<File>();
  const samples = [
    ["01", t("Clean invoice", "فاتورة سليمة")],
    ["09", t("Incorrect total", "خطأ في الإجمالي")],
    ["17", t("Line item error", "خطأ في أحد البنود")],
  ];
  async function upload(input: File | string) {
    if (busy) return;
    fail(null);
    setBusy(true);
    try {
      let pdf;
      if (typeof input === "string") {
        const res = await fetch("/" + input);
        if (!res.ok) throw Error(t("Sample unavailable", "النموذج غير متاح"));
        pdf = new File([await res.blob()], input, { type: "application/pdf" });
      } else pdf = input;
      if (pdf.size > 5 * 1024 * 1024)
        throw Error(
          t("Choose a PDF under 5 MB.", "اختر ملفاً أصغر من ٥ ميغابايت."),
        );
      const data = new FormData();
      data.append("file", pdf);
      view(await request<InvoiceResult>("/staff/invoices", data, session));
      select(undefined);
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  }
  async function load() {
    if (busy) return;
    viewSaved(true);
    fail(null);
    setBusy(true);
    try {
      save(
        (
          await request<{ invoices: InvoiceResult[] }>(
            "/staff/invoices",
            undefined,
            session,
          )
        ).invoices,
      );
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  }
  const filtered = list.filter((i) =>
    [i.file_name, i.invoice.invoice_number, i.invoice.supplier_name]
      .join(" ")
      .toLowerCase()
      .includes(query.trim().toLowerCase()),
  );
  if (detail) return <Detail item={detail} back={() => view(undefined)} />;
  return (
    <section className="invoices">
      <div className="between sectionTitle">
        <h1>{t("Supplier invoices", "فواتير الموردين")}</h1>
        <div className="tabs">
          <button
            disabled={busy}
            aria-pressed={!saved}
            onClick={() => {
              viewSaved(false);
              fail(null);
            }}
          >
            {t("New invoice", "فاتورة جديدة")}
          </button>
          <button disabled={busy} aria-pressed={saved} onClick={load}>
            {t("Saved invoices", "الفواتير المحفوظة")}
          </button>
        </div>
      </div>
      <ErrorNotice error={error} />
      {busy ? (
        <div className="loading" role="status">
          <LoaderCircle className="spin" />
          {saved
            ? t("Loading invoices…", "جارٍ التحميل…")
            : t("Checking invoice…", "جارٍ التحقق من الفاتورة…")}
        </div>
      ) : saved ? (
        <section>
          <div className="between search">
            <label className="inline">
              <Search size={17} />
              <input
                type="search"
                value={query}
                onChange={(e) => search(e.target.value)}
                placeholder={t(
                  "Search recent invoices",
                  "ابحث في الفواتير الأخيرة",
                )}
                aria-label={t(
                  "Search recent invoices",
                  "ابحث في الفواتير الأخيرة",
                )}
              />
            </label>
            <button
              className="plain"
              aria-label={t("Refresh", "تحديث")}
              onClick={load}
            >
              <RefreshCw size={17} />
            </button>
          </div>
          {!filtered.length && !error && (
            <p>{t("No matching invoices.", "لا توجد فواتير مطابقة.")}</p>
          )}
          {filtered.map((item) => (
            <button
              key={item.invoice_id}
              className="invoiceRow"
              onClick={() => view(item)}
            >
              <span className="tile">
                <FileText />
              </span>
              <span>
                <strong>
                  <bdi>{item.invoice.supplier_name || item.file_name}</bdi>
                </strong>
                <small dir="auto">
                  {item.file_name} · #{item.invoice.invoice_number || "—"}
                </small>
              </span>
              <bdi dir="ltr">{jod(item.invoice.total)} JOD</bdi>
              <Status item={item} />
              <ArrowUpRight size={16} />
            </button>
          ))}
        </section>
      ) : (
        <div className="invoiceStart">
          {import.meta.env.VITE_SAMPLE_ONLY === "true" ? (
            <div className="drop">
              <div className="tile">
                <FileText />
              </div>
              <h2>{t("Demo invoices", "فواتير تجريبية")}</h2>
              <small>
                {t(
                  "Use one of the three samples. Personal uploads are disabled.",
                  "اختر إحدى الفواتير الثلاث. رفع الملفات الشخصية غير متاح.",
                )}
              </small>
            </div>
          ) : (
            <div
              className="drop"
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault();
                select(e.dataTransfer.files[0]);
              }}
            >
              <div className="tile">
                <Upload />
              </div>
              <h2>{file?.name || t("Drop a PDF here", "أفلِت ملف PDF هنا")}</h2>
              <small>
                {t(
                  "Text-based PDF · Up to 5 MB",
                  "ملف نصي بصيغة PDF · حتى ٥ ميغابايت",
                )}
              </small>
              <div className="inline">
                <label className="secondary file">
                  {t("Choose file", "اختر ملفاً")}
                  <input
                    type="file"
                    accept=".pdf,application/pdf"
                    onChange={(e) => select(e.target.files?.[0])}
                  />
                </label>
                {file && (
                  <button className="primary" onClick={() => upload(file)}>
                    {t("Check and save", "تحقق واحفظ")}
                  </button>
                )}
              </div>
              <small>
                {t(
                  "Use fictional data only. Extracted text goes to the AI provider.",
                  "استخدم بيانات وهمية فقط. يُرسل النص المستخرج إلى مزوّد الذكاء الاصطناعي.",
                )}
              </small>
            </div>
          )}
          <section>
            <h2>{t("Try a sample", "جرّب نموذجاً")}</h2>
            <p>
              {t(
                "Select an invoice to check and save it.",
                "اختر فاتورة لفحصها وحفظها.",
              )}
            </p>
            {samples.map(([id, label]) => {
              const name = "invoice_" + id + ".pdf";
              return (
                <div className="sample" key={id}>
                  <button onClick={() => upload(name)}>
                    <FileText size={20} />
                    <span>
                      {label}
                      <small>{name}</small>
                    </span>
                  </button>
                  <a
                    href={"/" + name}
                    download
                    aria-label={t("Download ", "تحميل ") + name}
                  >
                    <Download size={18} />
                  </a>
                </div>
              );
            })}
          </section>
        </div>
      )}
    </section>
  );
}
