import { useContext, useEffect, useRef, type ReactNode } from "react";
import { ArrowUp, LoaderCircle, X, AlertCircle } from "lucide-react";
import { Locale, RequestError, useText } from "./api";
import mark from "./mark.svg";

export function Brand() {
  return (
    <span className="brand" dir="ltr">
      <img src={mark} alt="" />
      ShopMate
    </span>
  );
}
export function ErrorNotice({ error }: { error: unknown }) {
  const ar = useContext(Locale);
  if (!error) return null;
  const messages: Record<number, string> = {
    0: "تعذر الاتصال بالخادم. حاول مرة أخرى.",
    401: "تحقق من البريد الإلكتروني وكلمة المرور.",
    403: "لا يمكنك الوصول إلى هذه الصفحة.",
    404: "لم يتم العثور على الطلب في حسابك.",
    413: "يجب ألا يتجاوز حجم الملف ٥ ميغابايت.",
    429:
      error instanceof RequestError &&
      error.retryAfter > 0 &&
      error.retryAfter <= 60
        ? "طلبات كثيرة. حاول مرة أخرى بعد " + error.retryAfter + " ثانية."
        : "تجاوزت الحد المسموح به للطلبات. حاول لاحقاً.",
    503: "الخدمة غير متاحة مؤقتاً. حاول لاحقاً.",
  };
  return (
    <div className="error" role="alert">
      <AlertCircle size={17} />
      {(ar && error instanceof RequestError && messages[error.status]) ||
        (error instanceof Error ? error.message : String(error))}
    </div>
  );
}
export function Modal({
  title,
  close,
  children,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const t = useText();
  useEffect(() => {
    const el = ref.current!;
    el.showModal();
    return () => el.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={title}
      onCancel={close}
      onClick={(e) => {
        if (e.target === ref.current) close();
      }}
    >
      <div className="modal">
        <div className="between">
          <h2>{title}</h2>
          <button
            className="icon"
            aria-label={t("Close", "إغلاق")}
            onClick={close}
          >
            <X />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  );
}
export function Composer({
  value,
  change,
  submit,
  busy,
  placeholder,
}: {
  value: string;
  change: (s: string) => void;
  submit: (s: string) => void;
  busy: boolean;
  placeholder: string;
}) {
  const t = useText();
  return (
    <form
      className="composer"
      onSubmit={(e) => {
        e.preventDefault();
        if (!busy && value.trim()) submit(value.trim());
      }}
    >
      <textarea
        dir="auto"
        aria-label={placeholder}
        placeholder={placeholder}
        rows={1}
        maxLength={1000}
        value={value}
        onChange={(e) => change(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            e.currentTarget.form?.requestSubmit();
          }
        }}
      />
      <button
        className="send"
        disabled={busy || !value.trim()}
        aria-label={t("Send", "إرسال")}
      >
        {busy ? <LoaderCircle className="spin" /> : <ArrowUp />}
      </button>
    </form>
  );
}
export function RichText({ text }: { text: string }) {
  // Render model output as text, permitting emphasis only.
  return (
    <div className="prose" dir="auto">
      {text
        .split(/(\*\*[^*]+\*\*)/g)
        .map((s, i) => (i % 2 ? <strong key={i}>{s.slice(2, -2)}</strong> : s))}
    </div>
  );
}
