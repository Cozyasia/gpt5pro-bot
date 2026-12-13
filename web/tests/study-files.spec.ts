import {test,expect} from '@playwright/test';

test('study attachment workspace is native on Web and Mini App',async({page})=>{
  const studyTask={id:'study-task',kind:'work_analysis',state:'completed',result:{text:'7 + 5 = 12'},prompt:'Учебный пример',work_workflow:'study_file'};
  const workTask={id:'work-task',kind:'work_analysis',state:'completed',result:{text:'Business'},prompt:'Деловой анализ',work_workflow:'analysis_file'};
  await page.route('**/api/v1/**',async route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/balance')) return route.fulfill({json:{credits:100,unlimited:true,owner:true}});
    if(path.endsWith('/tasks')) return route.fulfill({json:[studyTask,workTask]});
    if(path.endsWith('/tools-status')) return route.fulfill({json:{analysis:true,speech:true}});
    return route.fulfill({json:[]});
  });
  await page.addInitScript(()=>localStorage.setItem('neyronix_access_token','local-test-token'));
  for(const path of ['/app?feature=study','/miniapp.html?feature=study']){
    await page.goto(path);
    await page.getByLabel('Учебные сценарии').getByRole('button',{name:/Задание по фото или документу/}).click();
    await expect(page.getByRole('heading',{name:'Задание по фото или документу',exact:true})).toBeVisible();
    await expect(page.getByLabel('Файл PDF, DOCX, XLSX, CSV, TXT или изображение')).toBeVisible();
    await page.getByRole('button',{name:/Учебный пример/}).click();
    await expect(page.getByText('7 + 5 = 12',{exact:true})).toBeVisible();
    await expect(page.getByRole('button',{name:/Деловой анализ/})).toHaveCount(0);
    await page.getByRole('button',{name:'← Учёба',exact:true}).click();
    await expect(page.getByLabel('Ваш запрос')).toBeVisible();
  }
});
