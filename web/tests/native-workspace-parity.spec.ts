import { test, expect } from '@playwright/test';

test.beforeEach(async ({page})=>{
  await page.route('**/api/v1/**',async route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/balance')) return route.fulfill({json:{credits:1000,unlimited:true,owner:true,pilot:true}});
    if(path.endsWith('/catalog/models')) return route.fulfill({json:{items:[],categories:[]}});
    if(path.endsWith('/video-status')) return route.fulfill({json:{continuation:true}});
    if(path.endsWith('/music-clip-status')) return route.fulfill({json:{ready:true,owner_pilot:true}});
    if(path.endsWith('/pricing')) return route.fulfill({json:{marketplace_topups_enabled:false,topup_packages:[]}});
    return route.fulfill({json:[]});
  });
  await page.addInitScript(()=>localStorage.setItem('neyronix_access_token','local-test-token'));
});

test('native website video workspace and old robot link',async({page})=>{
  for(const path of ['/app?feature=video','/app?section=scenarios&mode=video']){
    await page.goto(path);
    await expect(page.getByRole('heading',{name:'AI-Видео',exact:true})).toBeVisible();
    await expect(page.getByLabel('Видеосценарии').getByRole('button')).toHaveCount(7);
    await page.getByRole('button',{name:/Продолжить MP4/}).click();
    await expect(page.getByRole('heading',{name:'Продолжить видео',exact:true})).toBeVisible();
  }
});
test('Mini App preserves return from native video tool and robot menu',async({page})=>{
  await page.goto('/miniapp.html');
  await page.locator('.miniapp-mode-card').filter({hasText:'AI-Видео'}).click();
  await page.getByRole('button',{name:/Продолжить MP4/}).click();
  await expect(page.getByRole('heading',{name:'Продолжить видео',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'← AI-Видео'}).click();
  await expect(page.getByRole('heading',{name:'Создать видео',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'← Все направления'}).click();
  await expect(page.locator('.miniapp-mode-card')).toHaveCount(11);
});
test('website exposes actual music clip, retouch and property room',async({page})=>{
  await page.goto('/app?feature=music');
  await page.getByRole('button',{name:/Музыкальный клип/}).click();
  await expect(page.getByRole('heading',{name:'Музыкальный видеоклип',exact:true})).toBeVisible();
  await page.goto('/app?feature=work&workflow=retouch');
  await expect(page.getByRole('heading',{name:'Ретушь и удаление объектов',exact:true})).toBeVisible();
  await page.goto('/app?feature=work&workflow=property');
  await expect(page.getByRole('heading',{name:'Создать видео по фото объекта',exact:true})).toBeVisible();
});
