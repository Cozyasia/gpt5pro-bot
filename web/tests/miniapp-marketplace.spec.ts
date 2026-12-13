import { test, expect } from '@playwright/test';

test('Mini App retains eleven robot cards and opens native marketplace workspace', async ({ page }) => {
  await page.route('**/api/v1/**', async route => {
    const path = new URL(route.request().url()).pathname;
    if(path.endsWith('/balance')) return route.fulfill({json:{credits:1000,unlimited:true}});
    if(path.endsWith('/pricing')) return route.fulfill({json:{marketplace_topups_enabled:false,topup_packages:[]}});
    return route.fulfill({json:[]});
  });
  await page.addInitScript(() => localStorage.setItem('neyronix_access_token','local-test-token'));
  await page.goto('/miniapp.html');
  await expect(page.locator('.miniapp-mode-card')).toHaveCount(11);
  await expect(page.getByRole('button',{name:'∞ Безлимит'})).toBeVisible();
  await page.locator('.miniapp-mode-card').filter({hasText:'Маркетплейсы'}).click();
  await expect(page.getByRole('heading',{name:'Marketplace',exact:true})).toBeVisible();
  await expect(page.getByRole('radio',{name:/Полный комплект/})).toBeVisible();
  await page.getByRole('radio',{name:/Полный комплект/}).click();
  await expect(page.getByText('Выбрано: 3 из 3.')).toBeVisible();
  await page.getByRole('radio',{name:/Видеообзор товара/}).click();
  await expect(page.getByPlaceholder('Только проверенные сведения о товаре. Этот текст будет произнесён в ролике.')).toBeVisible();
  await page.getByRole('button',{name:'← Все направления'}).click();
  await expect(page.locator('.miniapp-mode-card')).toHaveCount(11);
});
