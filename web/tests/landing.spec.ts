import { test, expect } from '@playwright/test';

test('public landing presents NEYRONIX and a web entry point', async ({ page }) => {
  await page.goto('/');

  await expect(page.getByRole('heading', { name: /NEYRONIX/i })).toBeVisible();
  await expect(page.getByText(/текст.*изображения.*видео.*голоса/i)).toBeVisible();
  await expect(page.getByRole('link', { name: /открыть платформу в веб-браузере/i })).toBeVisible();
  await expect(page.getByRole('link', { name: /начать в web/i })).toBeVisible();
});

test('isolated WebApp catalog preview stays separately addressable', async ({ request }) => {
  const response = await request.get('/studio_menu.html');

  expect(response.ok()).toBeTruthy();
  const body = await response.text();
  expect(body).toContain('Открыть платформу в веб-браузере');
  expect(body).toContain('NEYRONIX WebApp');
});
