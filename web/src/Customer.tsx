import { useContext, useState, useEffect, useRef } from "react";
import {
  Check,
  ChevronDown,
  FileText,
  Package,
  Plus,
  RotateCcw,
  ShieldCheck,
  Ticket,
  Truck,
} from "lucide-react";
import Markdown from "react-markdown";
import gfm from "remark-gfm";
import {
  request,
  useText,
  Locale,
  jod,
  dateLabel,
  type Session,
  type Reply,
  type Order,
  type OrderSummary,
} from "./api";
import { Composer, ErrorNotice, Modal, RichText } from "./shared";
import parcel from "./parcel.svg";
import mark from "./mark.svg";
declare const __POLICIES__: Record<string, string>;
const policies = __POLICIES__;
const arabicNames: Record<string, string> = {
  returns: "الإرجاع",
  warranty: "الضمان",
  privacy: "الخصوصية",
  shipping: "الشحن",
  payment: "الدفع",
  branches: "الفروع",
  installments: "التقسيط",
  cancellation: "الإلغاء",
};
type Turn = { question: string; reply?: Reply; error?: unknown };
const states: Record<string, [string, string]> = {
  pending: ["Pending", "قيد الانتظار"],
  processing: ["Processing", "قيد المعالجة"],
  shipped: ["Shipped", "تم الشحن"],
  delivered: ["Delivered", "تم التسليم"],
  cancelled: ["Cancelled", "ملغى"],
  returned: ["Returned", "تم الإرجاع"],
};

function OrderPanel({
  session,
  selected,
  pick,
  ask,
  busy,
}: {
  session: Session;
  selected: number | null;
  pick: React.Dispatch<React.SetStateAction<number | null>>;
  ask: (q: string) => void;
  busy: boolean;
}) {
  const t = useText(),
    ar = useContext(Locale);
  const [list, setList] = useState<OrderSummary[]>();
  const [order, setOrder] = useState<Order>();
  const [error, fail] = useState<unknown>();
  const [version, update] = useState(0);
  const cache = useRef(new Map<number, { order: Order; expires: number }>());
  useEffect(() => {
    const ctrl = new AbortController();
    fail(null);
    request<OrderSummary[]>("/orders", undefined, session, ctrl.signal)
      .then((rows) => {
        setList(rows);
        const active = rows.find((row) => row.status === "shipped") ?? rows[0];
        if (active) pick((current) => current ?? active.order_id);
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) fail(e);
      });
    return () => ctrl.abort();
  }, [session, pick, version]);
  useEffect(() => {
    if (!selected) return;
    const ctrl = new AbortController();
    fail(null);
    const entry = cache.current.get(selected);
    if (entry && entry.expires > Date.now()) {
      setOrder(entry.order);
      return;
    }
    setOrder(undefined);
    request<Order>("/orders/" + selected, undefined, session, ctrl.signal)
      .then((row) => {
        if (ctrl.signal.aborted) return;
        cache.current.set(selected, {
          order: row,
          expires: Date.now() + 60000,
        });
        setOrder(row);
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) fail(e);
      });
    return () => ctrl.abort();
  }, [selected, session, version]);
  const status = (key: string) => states[key]?.[ar ? 1 : 0] ?? key;
  const stage = ["pending", "processing", "shipped", "delivered"].indexOf(
    order?.status ?? "",
  );
  return (
    <aside className="panel order" id="orders" tabIndex={-1}>
      <div className="art">
        <img src={parcel} alt="" />
      </div>
      <div className="pad">
        <div className="between">
          <h2>{t("My orders", "طلباتي")}</h2>
          {list?.length && selected ? (
            <label className="select">
              <select
                aria-label={t("Select order", "اختر الطلب")}
                value={selected}
                onChange={(e) => pick(Number(e.target.value))}
                dir="ltr"
              >
                {!list.some((o) => o.order_id === selected) && (
                  <option value={selected}>#{selected}</option>
                )}
                {list.map((o) => (
                  <option value={o.order_id} key={o.order_id}>
                    #{o.order_id}
                  </option>
                ))}
              </select>
              <ChevronDown size={14} />
            </label>
          ) : null}
        </div>
        {error ? (
          <>
            <ErrorNotice error={error} />
            <button
              className="textlink"
              onClick={() => {
                pick(null);
                cache.current.clear();
                update(version + 1);
              }}
            >
              {t("Reload orders", "إعادة التحميل")}
            </button>
          </>
        ) : !order || order.order_id !== selected ? (
          <p className="hint">
            {list?.length === 0
              ? t("No orders yet.", "لا توجد طلبات بعد.")
              : t("Loading orders…", "جارٍ تحميل الطلبات…")}
          </p>
        ) : (
          <>
            <div className="orderState between">
              <span className={"badge " + (stage < 0 ? "warn" : "")}>
                {status(order.status)}
              </span>
              <time>{dateLabel(order.created_at, ar)}</time>
            </div>
            {stage !== -1 && (
              <div className="track">
                {[0, 2, 3].map((n, i) => (
                  <span key={n} className={stage >= n ? "done" : ""}>
                    {
                      [
                        t("Placed", "تم الطلب"),
                        status("shipped"),
                        status("delivered"),
                      ][i]
                    }
                  </span>
                ))}
              </div>
            )}
            <hr />
            {order.items.map((item, i) => (
              <div className="lineItem" key={i}>
                <strong dir="auto">{item.product_name}</strong>
                <span dir="ltr">× {item.quantity}</span>
              </div>
            ))}
            <hr />
            <div className="pair">
              <span>{t("Destination", "الوجهة")}</span>
              <bdi>{order.shipping_city}</bdi>
            </div>
            <div className="pair">
              <span>{t("Total", "الإجمالي")}</span>
              <bdi dir="ltr">{jod(order.total_jod)} JOD</bdi>
            </div>
            <button
              className="secondary full"
              disabled={busy}
              onClick={() =>
                ask(
                  t(
                    "Where is order #" + selected + "?",
                    "ما حالة طلبي رقم " + selected + "؟",
                  ),
                )
              }
            >
              <Truck size={17} />
              {stage === 2
                ? t("Track this order", "تتبّع هذا الطلب")
                : t("Check order status", "تحقق من حالة الطلب")}
            </button>
          </>
        )}
      </div>
    </aside>
  );
}

function TicketButton({
  session,
  message,
}: {
  session: Session;
  message: string;
}) {
  const t = useText();
  const [sent, setSent] = useState<number>(),
    [busy, setBusy] = useState(false),
    [error, fail] = useState<unknown>();
  async function submit() {
    if (busy) return;
    setBusy(true);
    fail(null);
    try {
      const result = await request<{ ticket_id: number }>(
        "/tickets",
        { message },
        session,
      );
      setSent(result.ticket_id);
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  }
  return sent ? (
    <p role="status">
      {t("Ticket created", "تم إنشاء التذكرة")} #{sent}
    </p>
  ) : (
    <>
      <button disabled={busy} className="secondary" onClick={submit}>
        <Ticket size={16} />
        {t("Open a support ticket", "فتح تذكرة دعم")}
      </button>
      <ErrorNotice error={error} />
    </>
  );
}
function Response({ turn, session }: { turn: Turn; session: Session }) {
  const t = useText(),
    ar = useContext(Locale);
  const [file, open] = useState("");
  const { reply } = turn;
  const title = (s: string) => {
    const name = s.replace(/\.md$/, "");
    return ar
      ? arabicNames[name] || name
      : name[0].toUpperCase() + name.slice(1);
  };
  if (turn.error) return <ErrorNotice error={turn.error} />;
  return (
    <div className="response">
      <div className="author">
        <img src={mark} alt="" />
        ShopMate
      </div>
      {!reply ? (
        <div role="status" className="waiting">
          {t("Working on your question", "جارٍ التحقق من سؤالك")}
          <i />
          <i />
          <i />
        </div>
      ) : (
        <>
          <RichText
            text={reply.answer
              .replace(/\[([\w-]+\.md)\]/g, (s, f) =>
                reply.citations.includes(f) ? "" : s,
              )
              .replace(/ +([.,،])/g, "$1")
              .trim()}
          />
          <div className="proof">
            {reply.citations
              .filter((s) => Object.hasOwn(policies, s))
              .map((s) => (
                <button className="source" key={s} onClick={() => open(s)}>
                  <FileText size={14} />
                  {title(s)}
                </button>
              ))}
            {!!reply.tool_activity.length && (
              <details>
                <summary>
                  <Check size={15} />
                  {t("Activity", "النشاط")} · {reply.tool_activity.length}
                  <ChevronDown size={13} />
                </summary>
                {reply.tool_activity.map((line, i) => (
                  <small key={i} dir="auto">
                    {line}
                  </small>
                ))}
              </details>
            )}
          </div>
          {!reply.answered && (
            <TicketButton message={turn.question} session={session} />
          )}
          {file && (
            <Modal title={title(file)} close={() => open("")}>
              <div className="policy" dir="ltr" lang="en">
                <Markdown remarkPlugins={[gfm]}>{policies[file]}</Markdown>
              </div>
            </Modal>
          )}
        </>
      )}
    </div>
  );
}
export default function Customer({ session }: { session: Session }) {
  const t = useText();
  const [selected, pick] = useState<number | null>(null);
  const [id, conversation] = useState(() => crypto.randomUUID());
  const [turns, setTurns] = useState<Turn[]>([]),
    [value, change] = useState(""),
    [busy, setBusy] = useState(false);
  const scroll = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = scroll.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [turns]);
  async function ask(question: string) {
    if (busy) return;
    if (window.matchMedia("(max-width:820px)").matches) window.scrollTo(0, 0);
    setBusy(true);
    change("");
    setTurns([...turns, { question }]);
    try {
      const reply = await request<Reply>(
        "/chat",
        { message: question, conversation_id: id },
        session,
      );
      setTurns([...turns, { question, reply }]);
      const checked = reply.tool_activity.flatMap(
        (s) => s.match(/^Checked order #(\d+)$/)?.slice(1) ?? [],
      );
      if (checked.length === 1) pick(Number(checked[0]));
    } catch (error) {
      setTurns([...turns, { question, error }]);
      change((v) => v || question);
    } finally {
      setBusy(false);
    }
  }
  const prompts = [
    {
      Icon: Package,
      text: selected
        ? t(
            "Where is order #" + selected + "?",
            "ما حالة طلبي رقم " + selected + "؟",
          )
        : t("Where is my latest order?", "ما حالة آخر طلب لي؟"),
    },
    {
      Icon: RotateCcw,
      text: t("How do returns work?", "كيف يمكنني إرجاع منتج؟"),
    },
    {
      Icon: ShieldCheck,
      text: t(
        "How long is the laptop warranty?",
        "ما مدة ضمان الحاسوب المحمول؟",
      ),
    },
  ];
  return (
    <main className="customer workspace">
      <section className="conversation">
        <div className="between">
          <h2>{t("Support chat", "محادثة الدعم")}</h2>
          <button
            className="plain mobileOrders"
            onClick={() => {
              const card = document.getElementById("orders");
              card?.focus();
              card?.scrollIntoView({ block: "start" });
            }}
          >
            <Package size={16} />
            {t("Orders", "طلباتي")}
          </button>
          <button
            className="plain"
            disabled={busy || (!turns.length && !value)}
            onClick={() => {
              conversation(crypto.randomUUID());
              setTurns([]);
              change("");
            }}
          >
            <Plus size={16} />
            {t("New chat", "محادثة جديدة")}
          </button>
        </div>
        <div className="history" ref={scroll} aria-live="polite">
          {turns.length === 0 ? (
            <div className="empty">
              <img className="heroMark" src={mark} alt="" />
              <h1>{t("How can I help?", "كيف يمكنني مساعدتك؟")}</h1>
              <p>
                {t(
                  "Ask in English or Arabic about orders, returns or warranty.",
                  "اسأل عن طلباتك أو الإرجاع أو الضمان بالعربية أو الإنجليزية.",
                )}
              </p>
              <div className="suggestions">
                {prompts.map(({ Icon, text }) => (
                  <button key={text} onClick={() => ask(text)}>
                    <Icon size={17} />
                    {text}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            turns.map((turn, i) => (
              <div key={id + i} className="turn">
                <div className="bubble" dir="auto">
                  {turn.question}
                </div>
                <Response turn={turn} session={session} />
              </div>
            ))
          )}
        </div>
        <div className="writer">
          <Composer
            {...{ value, change, busy }}
            submit={ask}
            placeholder={t("Ask ShopMate…", "اسأل شوب ميت…")}
          />
          <small>
            {t(
              "Shared demo account. Use fictional information only.",
              "حساب تجريبي مشترك. استخدم بيانات وهمية فقط.",
            )}
          </small>
        </div>
      </section>
      <OrderPanel {...{ session, selected, pick, ask, busy }} />
    </main>
  );
}
