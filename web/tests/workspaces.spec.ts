import { test, expect, type Page } from "@playwright/test";

const order = {
  order_id: 1271,
  status: "shipped",
  shipping_city: "Amman",
  created_at: "2026-10-27",
  total_jod: "868.840",
  items: [{ product_name: "ThinkPad E14", quantity: 1 }],
};
const invoice = {
  invoice_id: 4,
  status: "needs_review",
  file_name: "invoice_09.pdf",
  reasons: [{ code: "arithmetic", message: "Check the printed total." }],
  invoice: {
    supplier_name: "Zarqa Tech Wholesale",
    invoice_number: "55135",
    invoice_date: "2026-04-21",
    line_items: [
      {
        description: "Laptop",
        quantity: 1,
        unit_price: "500.000",
        line_total: "500.000",
      },
    ],
    total: "680.000",
    tax: "80.000",
    subtotal: "500.000",
  },
};
async function fits(page: Page) {
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBeTruthy();
}
test.beforeEach(async ({ page }) => {
  await page.route("**/api/**", async (route) => {
    const req = route.request(),
      path = new URL(req.url()).pathname.slice(4);
    if (path === "/auth/login")
      return route.fulfill({
        json: {
          role: req.postDataJSON().email.startsWith("staff")
            ? "staff"
            : "customer",
          expires_in: 3600,
          access_token: "test",
        },
      });
    expect(req.headers().authorization).toBe("Bearer test");
    switch (path) {
      case "/orders":
        return route.fulfill({
          json: [{ ...order, order_id: 1295, status: "cancelled" }, order],
        });
      case "/orders/1271":
        return route.fulfill({ json: order });
      case "/chat":
        return route.fulfill({
          json: {
            answered: true,
            answer: "تم الشحن [shipping.md]",
            citations: ["shipping.md"],
            tool_activity: ["Checked order #1271"],
          },
        });
      case "/staff/ask":
        return route.fulfill({
          json: {
            answer: "███",
            route: "data_question",
            data: {
              chart: { kind: "bar", x: "city", y: "orders" },
              sql: "SELECT city, orders",
              status: "answered",
              columns: ["city", "orders"],
              rows: [
                ["Amman", 11],
                ["Zarqa", 5],
              ],
              errors: [],
            },
          },
        });
      case "/staff/invoices":
        return route.fulfill({
          json:
            req.method() === "POST"
              ? { ...invoice, already_uploaded: true }
              : { invoices: [invoice] },
        });
      default:
        return route.abort();
    }
  });
  await page.goto("/");
  await fits(page);
});
test("customer order, bilingual policy and new conversation", async ({
  page,
}) => {
  await page.getByRole("button", { name: /Customer support/ }).click();
  await expect(page.getByText("ThinkPad E14")).toBeVisible();
  const first = page.waitForRequest("**/api/chat");
  await page.getByRole("button", { name: /Where is order/ }).click();
  const id = (await first).postDataJSON().conversation_id;
  await page.getByRole("button", { name: "Shipping" }).click();
  await expect(page.getByRole("dialog")).toContainText(
    "Changing the delivery address",
  );
  await page.keyboard.press("Escape");
  await page.locator(".language").click();
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await fits(page);
  await page.getByRole("button", { name: "محادثة جديدة" }).click();
  const second = page.waitForRequest("**/api/chat");
  await page.locator(".suggestions button").first().click();
  expect((await second).postDataJSON().conversation_id).not.toBe(id);
  await page.locator(".logout").click();
  await expect(page.locator(".welcome")).toBeVisible();
  await fits(page);
});
test("staff chart, SQL, invoice history and sample PDF", async ({ page }) => {
  await page.getByRole("button", { name: /Staff workspace/ }).click();
  await page.locator(".exampleList button").first().click();
  await expect(page.locator(".plot svg").first()).toBeVisible();
  await expect(page.getByText("███")).toBeHidden();
  await page.getByRole("button", { name: "Table", exact: true }).click();
  await expect(page.getByText("Amman")).toBeVisible();
  await expect(page.locator(".result pre")).toHaveCount(0);
  const query = page.getByRole("button", { name: "View query" });
  await query.click();
  const dialog = page.getByRole("dialog", { name: "SQL query" });
  await expect(dialog).toContainText("Read-only");
  await expect(dialog).toContainText("2 rows returned");
  await expect(dialog.locator("pre .keyword")).toHaveText("SELECT");
  // Verify the exact text without writing to the developer's clipboard.
  await page.evaluate(() => {
    Object.defineProperty(navigator, "clipboard", {
      value: {
        writeText: async (sql: string) => {
          document.body.dataset.copied = sql;
        },
      },
    });
  });
  await dialog.getByRole("button", { name: "Copy query" }).click();
  await expect(dialog.getByText("Copied")).toBeVisible();
  await expect(page.locator("body")).toHaveAttribute(
    "data-copied",
    "SELECT city, orders",
  );
  await fits(page);
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(page.getByText("Amman")).toBeVisible();
  await fits(page);
  await page.getByRole("button", { name: "Supplier invoices" }).click();
  await page.getByRole("button", { name: "Saved invoices" }).click();
  await page.getByRole("searchbox").fill("zarqa");
  await page.locator(".invoiceRow").click();
  await expect(page.getByText("+100.000 JOD")).toBeVisible();
  await page.getByText("Show calculation").click();
  await expect(page.getByText("500.000 + 80.000 = 580.000")).toBeVisible();
  await fits(page);
  await page.locator(".back").click();
  await page.getByRole("button", { name: "New invoice" }).click();
  const upload = page.waitForRequest(
    (r) => r.method() === "POST" && r.url().endsWith("/staff/invoices"),
  );
  await page.getByRole("button", { name: /Incorrect total/ }).click();
  expect(
    (await upload).postDataBuffer()?.includes(Buffer.from("%PDF-")),
  ).toBeTruthy();
  await expect(page.getByText("Already saved")).toBeVisible();
});
test("drafts have no execution badge and missing SQL has no icon", async ({
  page,
}) => {
  await page.getByRole("button", { name: /Staff workspace/ }).click();
  let failed = true;
  await page.route("**/api/staff/ask", (route) =>
    route.fulfill({
      json: {
        answer: "Unavailable",
        route: "data_question",
        data: {
          status: failed ? "failed" : "cannot_answer",
          sql: failed ? "SELECT bad_field" : null,
          errors: ["Unknown column"],
          rows: [],
          columns: [],
          chart: { kind: "table" },
        },
      },
    }),
  );
  await page.locator(".exampleList button").first().click();
  await page.getByRole("button", { name: "View SQL draft" }).click();
  const dialog = page.getByRole("dialog", { name: "Last SQL draft" });
  await expect(dialog).toContainText("SELECT bad_field");
  await expect(dialog).not.toContainText("Read-only");
  await dialog.getByText("Query errors").click();
  await expect(dialog).toContainText("Unknown column");
  await dialog.getByRole("button", { name: "Close" }).click();
  failed = false;
  await page.locator(".analytics textarea").fill("Try another question");
  await page.locator(".analytics .send").click();
  await expect(page.locator(".result")).toHaveCount(2);
  await expect(
    page.locator(".result").first().locator(".queryButton"),
  ).toHaveCount(0);
});
test("rate limit, retry and expired session", async ({ page }) => {
  await page.locator(".choice").last().click();
  await page.locator(".staffNav button").last().click();
  await page.route(
    "**/api/staff/invoices",
    (route) =>
      route.fulfill({ status: 429, json: { detail: "Retry in 10 seconds." } }),
    { times: 1 },
  );
  await page.getByRole("button", { name: "Saved invoices" }).click();
  await expect(page.getByRole("alert")).toHaveText("Retry in 10 seconds.");
  await page.getByRole("button", { name: "Refresh" }).click();
  await expect(page.locator(".invoiceRow")).toBeVisible();
  await page.route("**/api/staff/invoices", (route) =>
    route.fulfill({ status: 401, json: { detail: "Expired" } }),
  );
  await page.getByRole("button", { name: "Refresh" }).click();
  await expect(page.getByText(/Session expired/)).toBeVisible();
});
test("support ticket is sent only after a click", async ({ page }) => {
  let tickets = 0;
  await page.route("**/api/chat", (route) =>
    route.fulfill({
      json: {
        answered: false,
        answer: "I am unsure",
        citations: [],
        tool_activity: [],
      },
    }),
  );
  await page.route("**/api/tickets", (route) => {
    tickets++;
    return route.fulfill({ json: { ticket_id: 11 } });
  });
  await page.locator(".choice").first().click();
  await page.locator("textarea").fill("Do you sell gift cards?");
  await page.locator(".send").click();
  await expect(page.getByText("I am unsure")).toBeVisible();
  expect(tickets).toBe(0);
  await page.getByRole("button", { name: "Open a support ticket" }).click();
  await expect(page.getByText(/Ticket created/)).toBeVisible();
  expect(tickets).toBe(1);
});
