import { expect, test, type Page } from "@playwright/test";

const API_URL = process.env.VITE_API_URL ?? "http://localhost:8000";

async function updateStatus(
  page: Page,
  status: "in_progress" | "resolved" | "closed",
  visibleStatus: string,
): Promise<void> {
  const responsePromise = page.waitForResponse(
    (response) =>
      /\/tickets\/\d+$/.test(response.url()) &&
      response.request().method() === "PATCH",
  );

  await page.locator("#status").selectOption(status);

  const response = await responsePromise;
  expect(response.status()).toBe(200);
  await expect(
    page.getByText(`Status: ${visibleStatus}`, { exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("alert")).toHaveText(
    "Ticket status updated successfully!",
  );
}

test("employee can create, update, and close a ticket", async ({
  page,
  request,
}) => {
  const suffix = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  const email = `day16-e2e-${suffix}@example.com`;
  const password = "E2ePassword123!";
  let ticketId: number | undefined;
  let token: string | null = null;

  const registration = await request.post(`${API_URL}/users`, {
    data: { name: "Day 16 E2E Employee", email, password },
  });
  expect(registration.status()).toBe(201);

  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page).toHaveURL(/\/$/);

  token = await page.evaluate(() =>
    localStorage.getItem("ticket-ui-token"),
  );
  expect(token).not.toBeNull();

  try {
    await page.goto("/new");

    const title = `Day 16 lifecycle ${suffix}`;
    await page.getByLabel("Title").fill(title);
    await page
      .getByLabel("Description")
      .fill("Created by the Day 16 Playwright lifecycle test.");
    await page.getByLabel("Category").selectOption("network");
    await page.getByLabel("Priority").selectOption("high");
    await page.getByRole("button", { name: "Create Ticket" }).click();

    await expect(page).toHaveURL(/\/tickets\/\d+$/);
    const ticketIdMatch = page.url().match(/\/tickets\/(\d+)$/);
    expect(ticketIdMatch).not.toBeNull();
    ticketId = Number(ticketIdMatch![1]);

    await expect(
      page.getByRole("heading", { name: `Ticket #${ticketId}` }),
    ).toBeVisible();
    await expect(page.getByText("Status: open", { exact: true })).toBeVisible();

    await updateStatus(page, "in_progress", "in progress");
    await updateStatus(page, "resolved", "resolved");
    await updateStatus(page, "closed", "closed");
  } finally {
    if (ticketId !== undefined && token) {
      const cleanup = await request.delete(`${API_URL}/tickets/${ticketId}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      expect(cleanup.status()).toBe(204);
    }
  }
});
