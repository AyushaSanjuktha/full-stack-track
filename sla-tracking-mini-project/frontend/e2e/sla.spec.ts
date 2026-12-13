import { expect, test } from "@playwright/test";

const API_URL = process.env.VITE_API_URL ?? "http://localhost:8000";

test("SLA dashboard reflects a new high-priority ticket", async ({
  page,
  request,
}) => {
  const email = `sla-e2e-${Date.now()}@example.com`;
  const password = "E2ePassword123";

  const registration = await request.post(`${API_URL}/users`, {
    data: { name: "SLA E2E Employee", email, password },
  });
  expect(registration.status()).toBe(201);

  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page).toHaveURL(/\/$/);

  const token = await page.evaluate(() =>
    localStorage.getItem("ticket-ui-token")
  );
  expect(token).not.toBeNull();

  const creation = await request.post(`${API_URL}/tickets`, {
    headers: { Authorization: `Bearer ${token}` },
    data: {
      title: "SLA E2E high priority",
      description: "Created by the Playwright SLA test.",
      priority: "high",
    },
  });
  expect(creation.status()).toBe(201);

  await page.goto("/dashboard");

  await expect(page.getByTestId("dashboard-open-count")).toHaveText("1");
  await expect(page.getByTestId("dashboard-due-soon-count")).toHaveText("1");
  await expect(page.getByTestId("dashboard-overdue-count")).toHaveText("0");
  await expect(page.getByTestId("dashboard-high-count")).toHaveText("1");
});
