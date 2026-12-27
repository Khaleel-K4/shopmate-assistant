import { createContext, useContext } from "react";

export type Role = "customer" | "staff";
export type Session = { access_token: string; role: Role; expires_in: number };
export type OrderSummary = {
  order_id: number;
  created_at: string;
  status: string;
  total_jod: string;
};
export type Order = OrderSummary & {
  shipping_city: string;
  payment_method: string;
  items: { product_name: string; quantity: number }[];
};
export type Reply = {
  answer: string;
  answered: boolean;
  citations: string[];
  tool_activity: string[];
};
export type Data = {
  status: string;
  columns: string[];
  rows: (string | number | null | boolean)[][];
  sql: string | null;
  errors: string[];
  attempts: number;
  chart: { kind: "bar" | "line" | "table"; x: string | null; y: string | null };
};
export type Insight = { answer: string; data: Data | null; route: string };
export type InvoiceResult = {
  invoice_id: number;
  file_name?: string;
  uploaded_at?: string;
  status: "ok" | "needs_review";
  already_uploaded?: boolean;
  reasons: { code: string; message: string }[];
  invoice: {
    invoice_number: string | null;
    invoice_date: string | null;
    supplier_name: string | null;
    subtotal: string | null;
    total: string | null;
    tax: string | null;
    line_items: {
      description: string;
      quantity: number;
      unit_price: string;
      line_total: string;
    }[];
  };
};

export const Locale = createContext(false);
export function useText() {
  const ar = useContext(Locale);
  return (en: string, arabic: string) => (ar ? arabic : en);
}
export class RequestError extends Error {
  constructor(
    public status: number,
    message: string,
    public retryAfter = 0,
  ) {
    super(message);
  }
}
export async function request<T>(
  path: string,
  body?: object,
  session?: Session,
  signal?: AbortSignal,
): Promise<T> {
  const headers = new Headers();
  if (session) headers.set("Authorization", "Bearer " + session.access_token);
  const file = body instanceof FormData;
  if (body && !file) headers.set("Content-Type", "application/json");
  let response;
  try {
    response = await fetch("/api" + path, {
      headers,
      method: body ? "POST" : "GET",
      body: file ? body : JSON.stringify(body),
      cache: "no-store",
      signal: signal
        ? AbortSignal.any([signal, AbortSignal.timeout(120000)])
        : AbortSignal.timeout(120000),
    });
  } catch (err) {
    if (signal?.aborted) throw err;
    throw new RequestError(
      0,
      "Cannot reach ShopMate. Check your connection and try again.",
    );
  }
  if (!response.ok) {
    if (session && response.status === 401)
      window.dispatchEvent(new CustomEvent("expired", { detail: session }));
    const { detail } = await response.json().catch(() => ({}));
    throw new RequestError(
      response.status,
      typeof detail === "string"
        ? detail
        : "The request could not be completed. Please try again.",
      Number(response.headers.get("Retry-After")),
    );
  }
  return response.json();
}
export const jod = (value: string | null) =>
  value === null
    ? "—"
    : Number(value).toLocaleString("en-US", {
        minimumFractionDigits: 3,
        maximumFractionDigits: 3,
      });
export const dateLabel = (value: string, ar: boolean) =>
  new Date(value).toLocaleDateString(ar ? "ar" : "en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
