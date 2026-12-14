import {test,expect} from '@playwright/test';

test('music history playback, download and separate instrumental confirmation on both surfaces',async({page})=>{
  const task=(id:string,prompt:string)=>({id,kind:'audio',state:'completed',prompt,result:{model:'chirp-bluejay',tracks:[{index:0,title:prompt,name:'test.mp3',url:'/api/v1/music/tasks/'+id+'/tracks/0'}]}});
  const first=task('11111111-1111-4111-8111-111111111111','Первая песня');
  const second=task('22222222-2222-4222-8222-222222222222','Вторая песня');
  let confirms=0,links=0,loads=0,quoted:any;
  await page.route('**/api/v1/**',async route=>{
    const p=new URL(route.request().url()).pathname;
    if(p.endsWith('/balance'))return route.fulfill({json:{credits:100,unlimited:false}});
    if(p.endsWith('/tasks'))return route.fulfill({json:[first,second]});
    if(p.endsWith('/estimate')){quoted=route.request().postDataJSON().payload;return route.fulfill({json:{credits:60,provider:'comet-suno',estimate_token:'test'}});}
    if(p.endsWith('/confirm')){confirms++;return route.fulfill({json:first});}
    if(p.endsWith('/download-link')){links++;return route.fulfill({json:{url:'https://example.test/music.mp3',file_name:'music.mp3',expires_in:600}});}
    if(p.endsWith('/tracks/0')){loads++;return route.fulfill({contentType:'audio/mpeg',body:'synthetic browser fixture'});}
    if(p.endsWith(first.id))return route.fulfill({json:first});
    if(p.endsWith(second.id))return route.fulfill({json:second});
    return route.fulfill({json:[]});
  });
  await page.route('https://example.test/music.mp3',r=>r.fulfill({contentType:'application/octet-stream',headers:{'Content-Disposition':'attachment; filename=music.mp3'},body:'test'}));
  await page.addInitScript(()=>localStorage.setItem('neyronix_access_token','local-test-token'));
  for(const path of ['/app?feature=music','/miniapp.html?feature=music']){
    await page.goto(path);
    await expect(page.locator('.music-track audio')).toHaveCount(1);
    await page.locator('.music-history-item').filter({hasText:'Вторая песня'}).click();
    await expect(page.locator('.music-track')).toContainText('Вторая песня');
    const beforeLoads=loads;
    await page.locator('.music-history-item').filter({hasText:'Вторая песня'}).click();
    await expect.poll(()=>loads).toBeGreaterThan(beforeLoads);
    await page.getByRole('button',{name:'Скачать MP3'}).click();
    await expect.poll(()=>links).toBeGreaterThan(0);
    await page.getByLabel('Текст песни').fill('Тестовый куплет');
    await page.getByRole('button',{name:/Инструментал Композиция без вокала/}).click();
    await expect(page.getByLabel('Текст песни')).toBeDisabled();
    await page.getByLabel('Описание композиции').fill('Фортепиано и гитара');
    const before=confirms;
    await page.getByRole('button',{name:'Рассчитать стоимость'}).click();
    await expect(page.getByRole('heading',{name:'60 кредитов'})).toBeVisible();
    expect(quoted.instrumental).toBe(true);
    expect(quoted.lyrics).toBe('');
    expect(confirms).toBe(before);
    await page.getByRole('button',{name:'Подтвердить и создать за 60 кр.'}).click();
    await expect.poll(()=>confirms).toBe(before+1);
  }
});
