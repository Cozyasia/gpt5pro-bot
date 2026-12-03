import { test, expect } from '@playwright/test';

test('authenticated cabinet shows balance and mobile navigation', async ({ page }) => {
  await page.route('**/api/v1/billing/balance', async route => {
    await route.fulfill({ json: { credits: 100 } });
  });
  await page.route('**/api/v1/projects', async route => {
    await route.fulfill({ json: [{ id: 'p1', name: 'First project' }] });
  });
  await page.goto('/app?demo=1');

  await expect(page.getByText('100 кредитов')).toBeVisible();
  await expect(page.getByText('First project')).toBeVisible();
  await expect(page.getByRole('navigation')).toBeVisible();
  await expect(page.getByRole('link', { name: /создать/i })).toBeVisible();
});
