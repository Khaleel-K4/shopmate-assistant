import { lazy, Suspense, useState } from "react";
import {
  ChartColumn,
  FileText,
  ArrowUpRight,
  ChevronDown,
  Table2,
  LoaderCircle,
} from "lucide-react";
import { useText, request, type Session, type Insight, type Data } from "./api";
import { Composer, RichText, ErrorNotice } from "./shared";
import Invoices from "./Invoices";
import QueryButton from "./QueryButton";
import insightArt from "./insight.svg";
const Chart = lazy(() => import("./Chart"));

function Result({ data }: { data: Data }) {
  const t = useText();
  const graph = data.chart.kind !== "table" && data.status === "answered";
  const [table, showTable] = useState(!graph);
  return (
    <>
      {data.status === "answered" && (
        <>
          <div className="between chartHeader">
            <strong>
              {data.rows.length} {t("rows", "صفوف")}
            </strong>
            <div className="inline queryActions">
              {graph && (
                <div className="tabs">
                  <button
                    aria-pressed={!table}
                    onClick={() => showTable(false)}
                  >
                    <ChartColumn size={16} />
                    {t("Chart", "الرسم")}
                  </button>
                  <button aria-pressed={table} onClick={() => showTable(true)}>
                    <Table2 size={16} />
                    {t("Table", "الجدول")}
                  </button>
                </div>
              )}
              <QueryButton data={data} />
            </div>
          </div>
          {table ? (
            <div className="scrollTable">
              <table dir="ltr">
                <thead>
                  <tr>
                    {data.columns.map((name, i) => (
                      <th key={i}>{name.replaceAll("_", " ")}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {data.rows.map((row, i) => (
                    <tr key={i}>
                      {row.map((v, j) => (
                        <td key={j}>{String(v ?? "—")}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <Suspense fallback={<LoaderCircle className="spin" />}>
              <Chart data={data} />
            </Suspense>
          )}
        </>
      )}
      {data.status !== "answered" && <QueryButton data={data} />}
    </>
  );
}

function Analytics({
  session,
  goInvoices,
}: {
  session: Session;
  goInvoices: () => void;
}) {
  const t = useText();
  const [value, change] = useState(""),
    [busy, setBusy] = useState(false),
    [error, fail] = useState<unknown>();
  const [results, save] = useState<{ question: string; insight: Insight }[]>(
    [],
  );
  const examples = [
    t(
      "Show the number of orders per shipping city.",
      "اعرض عدد الطلبات حسب مدينة الشحن.",
    ),
    t("Show revenue by product category.", "اعرض الإيرادات حسب فئة المنتج."),
    t(
      "Show monthly orders for the last six months.",
      "كم عدد الطلبات في كل شهر من الأشهر الستة الماضية؟",
    ),
  ];
  async function ask(question: string) {
    if (busy) return;
    change(question);
    setBusy(true);
    fail(null);
    try {
      const insight = await request<Insight>(
        "/staff/ask",
        { question },
        session,
      );
      save([{ question, insight }, ...results]);
      change((v) => (v === question ? "" : v));
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="analytics">
      <div className="between analyticsIntro">
        <div>
          <h1>{t("Ask your data", "اسأل بياناتك")}</h1>
          <p>
            {t(
              "Explore store performance. Each question starts a new analysis.",
              "استكشف أداء المتجر. يبدأ كل سؤال تحليلاً جديداً.",
            )}
          </p>
        </div>
        <img src={insightArt} alt="" />
      </div>
      <Composer
        {...{ value, change, busy }}
        submit={ask}
        placeholder={t(
          "Ask about sales, orders or products…",
          "اسأل عن المبيعات أو الطلبات أو المنتجات…",
        )}
      />
      <ErrorNotice error={error} />
      {busy ? (
        <p role="status" className="waiting">
          {t("Analysing store data", "جارٍ تحليل بيانات المتجر")}
          <i />
          <i />
          <i />
        </p>
      ) : (
        results.length === 0 && (
          <div className="exampleList">
            <h3>{t("Try a question", "جرّب أحد هذه الأسئلة")}</h3>
            {examples.map((q) => (
              <button key={q} onClick={() => ask(q)}>
                {q}
                <ArrowUpRight size={17} />
              </button>
            ))}
          </div>
        )
      )}
      {results.map(({ question, insight }, i) => (
        <article className="panel result" key={results.length - i}>
          <h2 dir="auto">{question}</h2>
          {insight.data?.status === "answered" &&
          (insight.answer.length > 420 ||
            /[█▓]|\x60{3}/.test(insight.answer)) ? (
            <details className="longSummary">
              <summary>
                {t("View full assistant response", "عرض الإجابة الكاملة")}
                <ChevronDown size={14} />
              </summary>
              <RichText text={insight.answer} />
            </details>
          ) : (
            <RichText text={insight.answer} />
          )}
          {insight.route === "invoice_task" && (
            <button className="secondary" onClick={goInvoices}>
              {t("Open invoices", "عرض الفواتير")}
            </button>
          )}
          {insight.data && <Result data={insight.data} />}
        </article>
      ))}
    </section>
  );
}
export default function Staff({ session }: { session: Session }) {
  const t = useText();
  const [invoice, view] = useState(false);
  return (
    <main className="staff workspace">
      <nav className="staffNav">
        <button aria-pressed={!invoice} onClick={() => view(false)}>
          <ChartColumn size={18} />
          {t("Ask your data", "اسأل بياناتك")}
        </button>
        <button aria-pressed={invoice} onClick={() => view(true)}>
          <FileText size={18} />
          {t("Supplier invoices", "فواتير الموردين")}
        </button>
      </nav>
      <div hidden={invoice}>
        <Analytics session={session} goInvoices={() => view(true)} />
      </div>
      <div hidden={!invoice}>
        <Invoices session={session} />
      </div>
    </main>
  );
}
