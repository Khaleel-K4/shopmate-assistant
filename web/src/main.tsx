import { useEffect, useState, useContext, lazy, Suspense } from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowRight,
  BriefcaseBusiness,
  Languages,
  LogOut,
  MessagesSquare,
  LoaderCircle,
  Store,
} from "lucide-react";
import { Locale, useText, request, type Role, type Session } from "./api";
import { Brand, ErrorNotice, Modal } from "./shared";
import shop from "./store.svg";
import "@fontsource-variable/dm-sans";
import "@fontsource-variable/noto-sans-arabic";
import "./style.css";
import "./staff.css";
import "./responsive.css";
const Customer = lazy(() => import("./Customer"));
const Staff = lazy(() => import("./Staff"));

// Public, fictional identities from shopmate.demo_accounts. Both use normal auth.
const demos = {
  customer: { email: "hala.momani19@example.com", password: "demo1234" },
  staff: { email: "staff@example.com", password: "staff1234" },
};
function Login({
  enter,
  expired,
}: {
  enter: (session: Session) => void;
  expired: boolean;
}) {
  const t = useText();
  const [busy, setBusy] = useState<Role | "email" | null>(null);
  const [manual, setManual] = useState(false);
  const [error, fail] = useState<unknown>();
  async function login(kind: Role | "email", body: object) {
    if (busy) return;
    setBusy(kind);
    fail(null);
    try {
      enter(await request<Session>("/auth/login", body));
    } catch (e) {
      fail(e);
    } finally {
      setBusy(null);
    }
  }
  return (
    <main className="welcome">
      <section className="intro">
        <span className="overline">
          <i />
          {t("Interactive demo", "تجربة تفاعلية")}
        </span>
        <h1>
          {t("Welcome to", "أهلاً بك في")}
          <br />
          <bdi dir="ltr">
            ShopMate<span>.</span>
          </bdi>
        </h1>
        <p>
          {t(
            "Choose a role to explore the store.",
            "اختر دوراً لاستكشاف المتجر.",
          )}
        </p>
        <div className="choices">
          {(["customer", "staff"] as const).map((role) => {
            const customer = role === "customer";
            return (
              <button
                className="choice"
                key={role}
                disabled={!!busy}
                onClick={() => login(role, demos[role])}
              >
                <span className="tile">
                  {customer ? <MessagesSquare /> : <BriefcaseBusiness />}
                </span>
                <span>
                  <strong>
                    {customer
                      ? t("Customer support", "دعم العملاء")
                      : t("Staff workspace", "مساحة عمل الموظفين")}
                  </strong>
                  <small>
                    {customer
                      ? t(
                          "Track orders and ask about store policies",
                          "تتبّع الطلبات واستفسر عن سياسات المتجر",
                        )
                      : t(
                          "Explore sales and review supplier invoices",
                          "استكشف المبيعات وراجع فواتير الموردين",
                        )}
                  </small>
                </span>
                {busy === role ? (
                  <LoaderCircle className="spin" />
                ) : (
                  <ArrowRight className="forward" />
                )}
              </button>
            );
          })}
        </div>
        {!manual && <ErrorNotice error={error} />}
        {expired && (
          <p role="status">
            {t(
              "Session expired. Please sign in again.",
              "انتهت الجلسة. سجّل الدخول مجدداً.",
            )}
          </p>
        )}
        <button
          className="textlink"
          disabled={!!busy}
          onClick={() => {
            fail(null);
            setManual(true);
          }}
        >
          {t("Sign in with email", "تسجيل الدخول بالبريد الإلكتروني")}{" "}
          <ArrowRight size={15} className="forward" />
        </button>
      </section>
      <div className="scene">
        <img src={shop} alt="" />
      </div>
      {manual && (
        <Modal
          title={t("Sign in", "تسجيل الدخول")}
          close={() => {
            setManual(false);
            fail(null);
          }}
        >
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              login("email", Object.fromEntries(new FormData(e.currentTarget)));
            }}
          >
            <label>
              {t("Email", "البريد الإلكتروني")}
              <input
                type="email"
                name="email"
                dir="ltr"
                autoComplete="username"
                required
                maxLength={254}
              />
            </label>
            <label>
              {t("Password", "كلمة المرور")}
              <input
                name="password"
                type="password"
                dir="ltr"
                autoComplete="current-password"
                required
                maxLength={128}
              />
            </label>
            <ErrorNotice error={error} />
            <button className="primary" disabled={!!busy}>
              {t("Sign in", "دخول")}
            </button>
          </form>
        </Modal>
      )}
    </main>
  );
}
function App({ toggle }: { toggle: () => void }) {
  const ar = useContext(Locale),
    t = useText();
  const [session, enter] = useState<Session | null>(null);
  const [expired, setExpired] = useState(false);
  useEffect(() => {
    if (!session) return;
    const exit = () => {
      enter(null);
      setExpired(true);
    };
    function invalid(ev: Event) {
      if ((ev as CustomEvent).detail === session) exit();
    }
    const timer = setTimeout(exit, session.expires_in * 1000);
    window.addEventListener("expired", invalid);
    return () => {
      clearTimeout(timer);
      window.removeEventListener("expired", invalid);
    };
  }, [session]);
  return (
    <div className={"shell " + (!session ? "landing" : "")}>
      <header>
        <div className="nav between">
          <div className="inline">
            <Brand />
            {session && (
              <span className="role">
                {session.role === "staff"
                  ? t("Staff workspace", "مساحة عمل الموظفين")
                  : t("Customer support", "دعم العملاء")}
              </span>
            )}
          </div>
          <div className="inline">
            <button className="plain language" onClick={toggle}>
              <Languages size={17} />
              <span lang={ar ? "en" : "ar"}>{ar ? "English" : "العربية"}</span>
            </button>
            {session && (
              <button
                className="plain logout"
                aria-label={t("Sign out", "تسجيل الخروج")}
                onClick={() => enter(null)}
              >
                <LogOut size={17} />
                <span>{t("Sign out", "تسجيل الخروج")}</span>
              </button>
            )}
          </div>
        </div>
      </header>
      <Suspense
        fallback={
          <div className="loading" role="status">
            <LoaderCircle className="spin" />
            {t("Loading…", "جارٍ التحميل…")}
          </div>
        }
      >
        {!session ? (
          <Login
            enter={(s) => {
              setExpired(false);
              enter(s);
            }}
            expired={expired}
          />
        ) : session.role === "customer" ? (
          <Customer session={session} />
        ) : (
          <Staff session={session} />
        )}
      </Suspense>
      {!session && (
        <footer className="between">
          <span className="inline">
            <Store size={15} />
            {t(
              "Shared demo accounts · Use fictional data only",
              "حسابات تجريبية مشتركة · استخدم بيانات وهمية فقط",
            )}
          </span>
          <span>{t("English & Arabic", "العربية والإنجليزية")}</span>
        </footer>
      )}
    </div>
  );
}
function Root() {
  const [ar, set] = useState(localStorage.getItem("language") === "ar");
  useEffect(() => {
    document.documentElement.dir = ar ? "rtl" : "ltr";
    document.documentElement.lang = ar ? "ar" : "en";
    localStorage.setItem("language", ar ? "ar" : "en");
  }, [ar]);
  return (
    <Locale.Provider value={ar}>
      <App toggle={() => set(!ar)} />
    </Locale.Provider>
  );
}
createRoot(document.getElementById("root")!).render(<Root />);
