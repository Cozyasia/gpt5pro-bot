import {test,expect} from '@playwright/test';

test('assistant resumes owned history and starts separate dialogue on both surfaces',async({page})=>{
  const first={id:'11111111-1111-4111-8111-111111111111',kind:'text',state:'completed',result:'Принято.',prompt:'Запомни контрольный код',model_id:'gpt-chat',assistant_mode:'assistant'};
  let quoted: any;
  await page.route('**/api/v1/**',async route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/balance')) return route.fulfill({json:{credits:100,unlimited:true,owner:true}});
    if(path.endsWith('/tasks')) return route.fulfill({json:[first]});
    if(path.endsWith('/generations/estimate')){
      quoted=route.request().postDataJSON().payload;
      return route.fulfill({json:{credits:0,provider:'test',estimate_token:'test-quote'}});
    }
    return route.fulfill({json:[]});
  });
  await page.addInitScript(()=>localStorage.setItem('neyronix_access_token','local-test-token'));
  for(const path of ['/app?feature=assistant','/miniapp.html?feature=assistant']){
    await page.goto(path);
    await page.getByRole('button',{name:/Запомни контрольный код/}).click();
    await expect(page.getByText('Принято.',{exact:true})).toBeVisible();
    await page.getByRole('button',{name:'Продолжить диалог'}).click();
    await page.getByLabel('Ваш запрос').fill('Какой код?');
    await page.getByRole('button',{name:'Рассчитать стоимость'}).click();
    await expect(page.getByRole('button',{name:'Запустить за 0 кр.'})).toBeVisible();
    expect(quoted.parent_task_id).toBe(first.id);
    await page.getByRole('button',{name:'Новый диалог'}).click();
    await page.getByLabel('Ваш запрос').fill('Независимый вопрос');
    await page.getByRole('button',{name:'Рассчитать стоимость'}).click();
    await expect(page.getByRole('button',{name:'Запустить за 0 кр.'})).toBeVisible();
    expect(quoted.parent_task_id).toBeUndefined();
  }
});
