import { expect, test } from "@playwright/test";

const API_URL = process.env.VITE_API_URL ?? "http://localhost:8000";

test("PW-03 ticket creation rejects invalid details before sending", async ({
  page,
  request,
}) => {
  const suffix = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
  const email = `pw03-${suffix}@example.com`;
  const password = "E2ePassword123!";
  let ticketPosts = 0;

  page.on("request", (event) => {
    if (
      event.method() === "POST" &&
      new URL(event.url()).pathname === "/tickets"
    ) {
      ticketPosts += 1;
    }
  });

  const registration = await request.post(`${API_URL}/users`, {
    data: { name: "PW-03 Employee", email, password },
  });
  expect(registration.status()).toBe(201);

  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page).toHaveURL(/\/$/);

  await page.goto("/new");
  await expect(
    page.getByRole("heading", { name: "Create New Ticket" }),
  ).toBeVisible();

  await page.getByLabel("Title").fill("   ");
  await page.getByLabel("Description").fill("   ");
  await page.getByRole("button", { name: "Create Ticket" }).click();

  await expect(page).toHaveURL(/\/new$/);
  await expect(page.getByRole("alert")).toHaveText(
    "Title and description are required.",
  );
  expect(ticketPosts).toBe(0);

  await page.getByLabel("Title").fill(`PW-03 invalid ${suffix}`);
  await page
    .getByLabel("Description")
    .fill("Invalid user ID validation check.");
  await page.getByLabel("User ID").fill("0");

  const userInput = page.getByLabel("User ID");
  expect(
    await userInput.evaluate(
      (input) => (input as HTMLInputElement).checkValidity(),
    ),
  ).toBe(false);

  await page.getByRole("button", { name: "Create Ticket" }).click();
  await expect(page).toHaveURL(/\/new$/);
  expect(ticketPosts).toBe(0);
});
