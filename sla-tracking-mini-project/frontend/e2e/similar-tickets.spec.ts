import { expect, test, type Page, type Route } from "@playwright/test";

const TICKET_ID = 1;

const sourceTicket = {
  id: TICKET_ID,
  title: "VPN issue",
  description: "Cannot connect to the VPN from home.",
  priority: "high",
  category: "network",
  status: "open",
  user_id: 1,
  assignee_id: null,
  created_at: "2026-01-01T09:00:00+00:00",
  due_at: "2026-01-02T09:00:00+00:00",
};

const similarTicket = {
  id: 17,
  title: "VPN authentication failure after password reset",
  description: "Users cannot connect to the VPN after resetting a password.",
  status: "resolved",
  category: "network",
  priority: "high",
  similarity: 0.9123,
};

function similarResponse(items: unknown[]) {
  return {
    ticket_id: TICKET_ID,
    model: "gemini-embedding-001",
    dimensions: 768,
    limit: 3,
    items,
  };
}

const API_URL = process.env.VITE_API_URL ?? "http://localhost:8000";

function apiPath(pathname: string): (url: URL) => boolean {
  return (url) => url.origin === API_URL && url.pathname === pathname;
}

async function mockPageChrome(page: Page): Promise<void> {
  await page.addInitScript(() => {
    localStorage.setItem("ticket-ui-token", "playwright-test-token");
  });

  await page.route(apiPath("/tickets/1/comments"), (route: Route) =>
    route.fulfill({ json: [] })
  );
  await page.route(apiPath("/tickets/1"), (route: Route) =>
    route.fulfill({ json: sourceTicket })
  );
}

test("similar tickets panel shows loading then results", async ({ page }) => {
  await mockPageChrome(page);
  await page.route(apiPath("/tickets/1/similar"), async (route: Route) => {
    await new Promise((resolve) => setTimeout(resolve, 500));
    await route.fulfill({ json: similarResponse([similarTicket]) });
  });

  await page.goto("/tickets/1");

  await expect(page.getByText("Loading similar tickets...")).toBeVisible();
  const panel = page.getByRole("region", {
    name: "Similar Resolved Tickets",
  });
  await expect(panel).toBeVisible();
  await expect(panel.getByText(similarTicket.title)).toBeVisible();
  await expect(panel.getByLabel("91 percent similar")).toBeVisible();
  await expect(panel.getByText("Network", { exact: true })).toBeVisible();
  await expect(panel.getByText("High", { exact: true })).toBeVisible();
  await expect(panel.getByText("Resolved", { exact: true })).toBeVisible();
});

test("similar tickets panel shows the empty state", async ({ page }) => {
  await mockPageChrome(page);
  await page.route(apiPath("/tickets/1/similar"), (route: Route) =>
    route.fulfill({ json: similarResponse([]) })
  );

  await page.goto("/tickets/1");

  await expect(
    page.getByText("No similar resolved tickets found.")
  ).toBeVisible();
});

test("similar tickets panel shows a safe error without blocking the page", async ({
  page,
}) => {
  await mockPageChrome(page);
  await page.route(apiPath("/tickets/1/similar"), (route: Route) =>
    route.fulfill({
      status: 502,
      contentType: "application/problem+json",
      body: JSON.stringify({
        detail: "Gemini API request failed (500): upstream secret",
      }),
    })
  );

  await page.goto("/tickets/1");

  await expect(
    page.getByText("Similar resolved tickets are unavailable right now.")
  ).toBeVisible();
  await expect(page.getByText(/upstream secret/)).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "VPN issue" })).toBeVisible();
});

test("similar ticket links navigate to the suggested ticket", async ({
  page,
}) => {
  await mockPageChrome(page);
  await page.route(apiPath("/tickets/1/similar"), (route: Route) =>
    route.fulfill({ json: similarResponse([similarTicket]) })
  );
  await page.route(apiPath("/tickets/17/comments"), (route: Route) =>
    route.fulfill({ json: [] })
  );
  await page.route(apiPath("/tickets/17"), (route: Route) =>
    route.fulfill({
      json: { ...sourceTicket, id: 17, title: similarTicket.title },
    })
  );

  await page.goto("/tickets/1");
  await page.getByRole("link", { name: similarTicket.title }).click();

  await expect(page).toHaveURL(/\/tickets\/17$/);
});
