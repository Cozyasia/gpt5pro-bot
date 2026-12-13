import {test,expect} from '@playwright/test';

test('photo studio requires quote and restores protected downloads on both surfaces',async({page})=>{
  const id='11111111-1111-4111-8111-111111111111';
  const task={id,kind:'image',state:'completed',result:{image_url:'/api/v1/tasks/'+id+'/image',model:'gpt-image-2.6-flare'}};
  const image={id:'openai-images',name:'GPT Image',vendor:'OpenAI',category:'image',kind:'image',description:'Image creation',input_types:['text','image'],tags:[],credits:25,status:'ready',web_enabled:true,telegram_enabled:true,source:'native',room_status:'ready',image_edit_enabled:true,provider_model:'gpt-image-2.6-flare'};
  let confirms=0;
  let links=0;
  await page.route('**/api/v1/**',async route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/balance')) return route.fulfill({json:{credits:100,unlimited:false}});
    if(path.endsWith('/tasks')) return route.fulfill({json:[task]});
    if(path.endsWith('/catalog/models')) return route.fulfill({json:{items:[image],categories:[{id:'image',label:'Изображения'}]}});
    if(path.endsWith('/generations/estimate')) return route.fulfill({json:{credits:25,provider:'openai-images',estimate_token:'test'}});
    if(path.endsWith('/generations/confirm')){confirms++;return route.fulfill({json:task});}
    if(path.endsWith('/image/download-link')){links++;return route.fulfill({json:{url:'https://example.test/download.png',file_name:'test.png',expires_in:300}});}
    if(path.endsWith('/image'))return route.fulfill({contentType:'image/png',body:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScLbtAAAAABJRU5ErkJggg==','base64')});
    if(path.endsWith('/tasks/'+id))return route.fulfill({json:task});
    return route.fulfill({json:[]});
  });
  await page.route('https://example.test/download.png',r=>r.fulfill({status:200,contentType:'application/octet-stream',headers:{'Content-Disposition':'attachment; filename=test.png'},body:'test'}));
  await page.addInitScript(()=>localStorage.setItem('neyronix_access_token','local-test-token'));
  for(const path of ['/app?section=models&category=image','/miniapp.html?feature=photo']){
    await page.goto(path);
    await expect(page.getByRole('button',{name:'Скачать изображение ↓'})).toBeVisible();
    await page.getByRole('button',{name:'Скачать изображение ↓'}).click();
    await expect.poll(()=>links).toBeGreaterThan(0);
    const before=confirms;
    await page.getByLabel('Опишите, что нужно создать').fill('Синяя бутылка');
    await page.getByRole('button',{name:'Рассчитать стоимость'}).click();
    await expect(page.getByText('Стоимость: 25 кредитов. Генерация ещё не запущена.')).toBeVisible();
    expect(confirms).toBe(before);
    await page.getByRole('button',{name:'Подтвердить и запустить ✨'}).click();
    await expect.poll(()=>confirms).toBe(before+1);
  }
});
