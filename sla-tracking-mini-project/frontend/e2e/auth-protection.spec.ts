import { expect, test } from "@playwright/test";

const API_URL = process.env.VITE_API_URL ?? "http://localhost:8000";

test("PW-02 protected routes require valid authentication", async ({
  page,
  request,
}) => {
  const suffix = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  const email = `pw02-${suffix}@example.com`;
  const password = "E2ePassword123!";

  const registration = await request.post(`${API_URL}/users`, {
    data: { name: "PW-02 Employee", email, password },
  });
  expect(registration.status()).toBe(201);

  await page.goto("/new");
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole("heading", { name: "Log in" })).toBeVisible();

  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill("WrongPassword123!");
  await page.getByRole("button", { name: "Log in" }).click();

  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole("alert")).toHaveText(
    "Invalid email or password.",
  );

  const token = await page.evaluate(() =>
    localStorage.getItem("ticket-ui-token"),
  );
  expect(token).toBeNull();

  await page.goto("/");
  await expect(page).toHaveURL(/\/login$/);
});
