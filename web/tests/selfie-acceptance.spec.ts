import {test,expect} from '@playwright/test';

test('selfie displays actual quote, confirms separately and downloads saved result',async({page})=>{
  const id='11111111-1111-4111-8111-111111111111';
  const task={id,kind:'selfie',state:'completed',result:{image_url:'/api/v1/selfie/tasks/'+id+'/image'}};
  let confirms=0,links=0;
  await page.route('**/api/v1/**',async route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/balance'))return route.fulfill({json:{credits:100,unlimited:false}});
    if(path.endsWith('/tasks'))return route.fulfill({json:[task]});
    if(path.endsWith('/projects'))return route.fulfill({json:[{id:'p',name:'AI-Селфи'}]});
    if(path.endsWith('/assets'))return route.fulfill({json:{id:'a',upload_url:'/api/v1/assets/a/upload'}});
    if(path.endsWith('/upload'))return route.fulfill({json:{ok:true}});
    if(path.endsWith('/estimate'))return route.fulfill({json:{credits:45,provider:'comet-nano-banana',estimate_token:'test'}});
    if(path.endsWith('/confirm')){confirms++;return route.fulfill({json:task});}
    if(path.endsWith('/download-link')){links++;return route.fulfill({json:{url:'https://example.test/selfie.png',file_name:'selfie.png',expires_in:300}});}
    if(path.endsWith('/image'))return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"><rect width="1" height="1" fill="blue"/></svg>'});
    if(path.endsWith('/tasks/'+id))return route.fulfill({json:task});
    return route.fulfill({json:[]});
  });
  await page.route('https://example.test/selfie.png',r=>r.fulfill({status:200,contentType:'application/octet-stream',headers:{'Content-Disposition':'attachment; filename=selfie.png'},body:'test'}));
  await page.addInitScript(()=>localStorage.setItem('neyronix_access_token','local-test-token'));
  for(const path of ['/app?feature=selfie','/miniapp.html?feature=celebrity']){
    await page.goto(path);
    await page.getByRole('button',{name:'📚 История'}).click();
    await page.getByRole('button',{name:/AI-селфи готово/}).click();
    await expect(page.getByRole('button',{name:'Скачать изображение ↓'})).toBeVisible();
    await page.getByRole('button',{name:'Скачать изображение ↓'}).click();
    await expect.poll(()=>links).toBeGreaterThan(0);
    await page.locator('.selfie-upload input').evaluate((node)=>{
      const input=node as HTMLInputElement;
      const dt=new DataTransfer();
      dt.items.add(new File(['test'],'portrait.png',{type:'image/png'}));
      input.files=dt.files;
      input.dispatchEvent(new Event('change',{bubbles:true}));
    });
    const before=confirms;
    await page.getByRole('button',{name:'Рассчитать стоимость'}).click();
    await expect(page.getByText('Стоимость: 45 кредитов. Генерация ещё не запущена.')).toBeVisible();
    expect(confirms).toBe(before);
    await page.getByRole('button',{name:'Подтвердить и создать AI-селфи ✨'}).click();
    await expect.poll(()=>confirms).toBe(before+1);
  }
});
