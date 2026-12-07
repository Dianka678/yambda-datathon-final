import fs from 'node:fs/promises';
import path from 'node:path';
import vm from 'node:vm';
import {pathToFileURL} from 'node:url';
const root=process.cwd();
const runtime=process.env.RUNTIME_NODE_MODULES || path.join(process.env.USERPROFILE,'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules');
const skill=path.join(process.env.USERPROFILE,'.codex/plugins/cache/openai-primary-runtime/presentations/26.1205.12249/skills/presentations');
const {Presentation,PresentationFile}=await import(pathToFileURL(path.join(runtime,'@oai/artifact-tool/dist/artifact_tool.mjs')));
const {makeSpeakerNotesParagraphs,applyPresentationChartFont,finalizePresentation}=await import(pathToFileURL(path.join(skill,'container_tools/artifact_tool_utils.mjs')));
const {defineLayoutSlot,fillLayoutSlot,addSlideNumber}=await import(pathToFileURL(path.join(skill,'container_tools/native_layout_slots.mjs')));
const ppt=Presentation.create({slideSize:{width:1280,height:720}});
const C={bg:'#0B0B0D',fg:'#FFFFFF',muted:'#B6B6BE',yellow:'#FFDA00',orange:'#FF5335',panel:'#1B1B20',grid:'#3A3A42'};
const base='https://github.com/Dianka678/yambda-datathon-final/blob/main/';
const dash='https://dianka678.github.io/yambda-datathon-final/?week=37#weekly';
const out=path.join(root,'.git/five-minute-build'); await fs.mkdir(out,{recursive:true});
const pos=(x,y,w,h)=>({left:x,top:y,width:w,height:h});
const line=(fill='none',width=0)=>({style:'solid',fill,width});
const style=(pt=17,color=C.fg,bold=false)=>({typeface:'Arial',fontSize:pt+'pt',color,bold,verticalAlignment:'top',insets:0,wrap:'none',autoFit:'none'});
const master=ppt.masters.add('Yambda dark');
addSlideNumber(master,{position:pos(1180,674,40,20),style:style(10,C.muted)});
const layout=ppt.layouts.add('Main');layout.setParentLayoutId(master.id);
const titleSlot=defineLayoutSlot(layout,{name:'Title',type:'title',index:0,position:pos(56,44,1110,68),style:style(30,C.fg,true)});
const subSlot=defineLayoutSlot(layout,{name:'Subtitle',type:'subtitle',index:1,position:pos(56,122,1160,48),style:style(16,C.muted)});
const footSlot=defineLayoutSlot(layout,{name:'Source',type:'body',index:2,position:pos(56,671,1080,26),style:style(9.5,C.muted)});
const coverLayout=ppt.layouts.add('Cover');
const coverTitle=defineLayoutSlot(coverLayout,{name:'Title',type:'title',index:0,position:pos(56,220,715,235),style:style(40,C.fg,true)});
// Resolve the official SVG class into an inline fill for renderers without CSS support.
// Geometry, proportions and the official #ffee00 colour are unchanged.
const logo=Buffer.from((await fs.readFile('presentation/assets/yandex-music-yellow.svg','utf8')).replaceAll('class="cls-1"','fill="#ffee00" stroke-width="0"'));
const icon=Buffer.from((await fs.readFile('presentation/assets/yandex-music-icon-yellow.svg','utf8')).replaceAll('class="cls-1"','fill="#ffee00" stroke-width="0"'));
const notes=[],sources={},chartSlides=[];
function text(s,t,x,y,w,h,pt=17,color=C.fg,bold=false,name='Text'){const a=s.shapes.add({name,geometry:'textbox',position:pos(x,y,w,h),fill:'none',line:line()});a.text=t;a.text.style=style(pt,color,bold);return a;}
function rect(s,x,y,w,h,fill=C.panel){return s.shapes.add({name:'Panel',geometry:'rect',position:pos(x,y,w,h),fill,line:line()});}
const embedded=new Map();
for(const file of ['music-interest-cover.png','dashboard-week37-point.png','dashboard-transition.png','dashboard-retention.png','dashboard-qr.svg']) embedded.set(file,await fs.readFile('presentation/assets/'+file));
function image(s,file,x,y,w,h,alt){return s.images.add({blob:embedded.get(path.basename(file)),contentType:file.endsWith('.svg')?'image/svg+xml':'image/png',position:pos(x,y,w,h),fit:'contain',alt});}
function slide(title,sub,source,talk,seconds=0){const s=ppt.slides.add({layoutId:layout.id});s.background.fill=C.bg;fillLayoutSlot(s,titleSlot,title);fillLayoutSlot(s,subSlot,sub);fillLayoutSlot(s,footSlot,source);s.images.add({blob:icon,contentType:'image/svg+xml',position:pos(1190,43,34,34),alt:'Яндекс Музыка'});notes.push({title,talk,seconds,source});s.speakerNotes.text=makeSpeakerNotesParagraphs({cues:[talk],sources:[base+'reports/full-research-report.md',source]});return s;}
function chart(s,type,cats,series,x,y,w,h,{max=1,fmt='0.0%',labels=false,legend=true,direction='column',source='',min=0}={}){
 const n=ppt.slides.items.length;chartSlides.push(n);
 const c=s.charts.add(type,{position:pos(x,y,w,h),categories:cats,series:series.map((r,i)=>({name:r.name,values:r.values.map(v=>Number(v.toPrecision(12))),fill:r.color||[C.orange,C.yellow,C.muted][i],line:line(r.color||[C.orange,C.yellow,C.muted][i],3),marker:{symbol:'circle',size:7,fill:r.color||[C.orange,C.yellow,C.muted][i],line:line(r.color||[C.orange,C.yellow,C.muted][i],1)}})),hasLegend:legend,
 legend:{position:'bottom',overlay:false,textStyle:{typeface:'Arial',fontSize:'13pt',fill:C.fg}},barOptions:{direction,grouping:'clustered',gapWidth:100},
 xAxis:{visible:true,line:line(C.grid,1),textStyle:{typeface:'Arial',fontSize:'13pt',fill:C.muted},majorGridlines:null},
 yAxis:{visible:true,min,max,numberFormatCode:fmt.endsWith('%')?'0%':fmt,line:line(),textStyle:{typeface:'Arial',fontSize:'12pt',fill:C.muted},majorGridlines:line(C.grid,1)},
 dataLabels:{showValue:labels,position:type==='line'?'top':'outEnd',numberFormatCode:fmt,numberFormatSourceLinked:false,textStyle:{typeface:'Arial',fontSize:'14pt',fill:C.fg,bold:true}},
 chartFill:C.bg,plotAreaFill:C.bg,chartLine:line(),plotAreaLine:line()});applyPresentationChartFont(c,{fontFamily:'Arial'});
 sources['ppt/charts/chart'+Object.keys(sources).length+'.xml']=source;return c;
}
function stat(s,value,label,x,y,w=350,color=C.yellow){text(s,value,x,y,w,62,35,color,true);text(s,label,x,y+73,w,78,16,C.muted);}
function block(s,heading,body,x,y,w=340,h=220,pt=17){rect(s,x,y,w,h);text(s,heading,x+22,y+20,w-44,45,20,C.yellow,true,'Panel heading');text(s,body,x+22,y+82,w-44,h-94,pt);}
const load=async f=>JSON.parse(await fs.readFile('reports/experiments/'+f+'.json','utf8'));
const sw=await load('switch-followup'),bur=await load('artist-bursts'),clean=await load('cleaning-audit');
const ctx={window:{}};vm.createContext(ctx);vm.runInContext(await fs.readFile('dashboard/model-data.js','utf8'),ctx);
const diag=ctx.window.YAMBDA_MODEL_DIAGNOSTICS;
const durations=[15,25,25,25,25,35,25,25,30,30,20,20];

// 1. Dedicated cover. Official logo is embedded unchanged, illustration is decorative.
{
const s=ppt.slides.add({layoutId:coverLayout.id});s.background.fill=C.bg;
image(s,'presentation/assets/music-interest-cover.png',0,0,1280,720,'Оранжевая музыкальная нота на тёмном фоне');
s.images.add({blob:logo,contentType:'image/svg+xml',position:pos(56,59,320,39),alt:'Жёлтый логотип Яндекс Музыки'});
const ct=fillLayoutSlot(s,coverTitle,'Насколько хорошо\nрекомендации адаптируются\nпод выбор слушателя?');ct.text.style=style(34,C.fg,true);ct.position=pos(56,225,715,235);
text(s,'Изучаем, когда подхватывать интерес к артисту\nи как отличать всплеск от устойчивого вкуса',60,490,680,86,20,C.muted);
text(s,'Yambda Datathon · команда Dianka678 / emergreq / pakettu',60,650,950,27,12,C.muted);
const talk='Мы хотим понять, когда рекомендации стоит быстрее подстраивать под текущий выбор человека. Для этого смотрим, как после самостоятельного выбора артиста слушатель включает его другие треки, как долго сохраняется интерес и какие признаки помогают прогнозировать дальнейшее прослушивание.';
notes.push({title:'Исследовательский вопрос',talk,seconds:durations[0],source:'reports/full-research-report.md'});s.speakerNotes.text=makeSpeakerNotesParagraphs({cues:[talk],sources:[base+'reports/full-research-report.md','Официальный логотип: https://yandex.ru/support/music/ru/content-requirements/visual']});
}
// 2. EDA audit and exact copies.
{
const s=slide('Убрали точные копии, сохранили историю','Одна запись — прослушивание или реакция одного слушателя на один трек','Источники: full-profile.json · cleaning-audit.json · аудит всего файла',
'Мы проверили весь файл: почти 47,8 миллиона событий и семь исходных полей. Нашли 236 тысяч дополнительных точных копий. Они завышают число запусков и активность, поэтому в очищенном слое оставили по одной строке. Исходник сохранён. Разные события с одинаковым временем не удаляли: порядок внутри пяти секунд неизвестен.',durations[1]);
stat(s,'47 790 449','событий до очистки',56,203,360);stat(s,'47 554 219','после удаления точных копий',465,203,380);
text(s,'236 230 копий · 0,49%',56,382,700,45,24,C.yellow,true,'Panel heading');
chart(s,'bar',['Прослушивания','Реакции'],[{name:'Удалено копий',values:[225625,10605],color:C.orange}],58,438,730,200,{max:260000,fmt:'#,##0',labels:true,legend:false,source:'reports/experiments/cleaning-audit.json'});
block(s,'Зачем храним ID','uid — анонимный код\nслушателя: связывает\nего историю\n\nitem_id — код трека\nпомогает считать повторы\n\nВремя, источник и глубина\nнужны для сравнений',902,203,322,415);
}
// 3. No fake imputation, valid edges.
{
const s=slide('Пропуск не всегда означает ошибку','В прослушиваниях процент и длина известны. У реакций эти поля неприменимы','Источник: full-profile.json · cleaning-audit.json · FAQ Yambda',
'У прослушиваний пропусков процента и длины нет. У лайка нет собственного процента прослушивания, поэтому такие пустые поля сохраняем. Нули, полные прослушивания и значения выше ста процентов тоже оставляем: повтор фрагментов допускается форматом. Длинные треки не обрезаем, а сравниваем отдельно по длительности. Пропуски исторических признаков модели обрабатываем отдельно, только по обучающим данным.',durations[2]);
text(s,'Доля записей с пустым процентом, %',56,195,530,30,18,C.fg,true,'Panel heading');
chart(s,'bar',['Прослушивания','Реакции'],[{name:'Пустое поле',values:[0,1],color:C.orange}],56,250,525,305,{max:1.2,labels:true,legend:false,source:'reports/experiments/full-profile.json'});
text(s,'Базы: 46 467 212 прослушиваний\nи 1 323 237 реакций до очистки',70,571,530,57,13,C.muted);
text(s,'Края распределения сохраняем',681,195,530,35,18,C.fg,true,'Panel heading');
chart(s,'bar',['Ровно 0%','От 1% до 99%','Ровно 100%','Больше 100%'],[{name:'Доля прослушиваний',values:[3461280/46467212,(46467212-3461280-24734114-218145)/46467212,24734114/46467212,218145/46467212],color:C.yellow}],660,250,560,305,{max:.65,fmt:'0.00%',labels:true,legend:false,source:'reports/experiments/full-profile.json'});
text(s,'>100% — суммарно слушали дольше длины трека.\nСекунды ≈ длина × процент / 100.',681,571,530,60,13,C.muted);
}
// 4. Simplified editable ER and actual database.
{
const s=slide('PostgreSQL хранит данные и правила расчёта','Нормализованные события → SQL VIEW → кэш агрегатов → дашборд и ML','Источники: docs/database-defense.md · sql/demo/001_schema.sql · postgres-artist-research.json',
'Мы локально развернули PostgreSQL и загрузили 16,75 миллиона событий исследовательской когорты и каталог артистов. События связаны с пакетом загрузки, а версия анализа определяет периоды и состав данных. VIEW задают единые правила. Материализованные представления сохраняют тяжёлые агрегаты, чтобы не пересчитывать миллионы строк при каждом фильтре. Триггер проверяет готовность результата перед публикацией. Модель читает отдельный снимок признаков.',durations[3]);
const boxes=[];
const er=(name,body,x,y,w=300)=>{const b=rect(s,x,y,w,146);text(s,name,x+15,y+14,w-30,31,18,C.yellow,true,'Panel heading');text(s,body,x+15,y+54,w-30,85,14);return b;};
const a=er('Паспорт загрузки','core.load_batch\nPK batch_id\nоткуда данные · ревизия · SHA',56,200);
const b=er('События слушателей','core.event\nPK batch_id + source_row\nFK batch_id · кто / что / когда',56,430);
const c=er('Версия исследования','analytics.analysis_run\nPK analysis_run_id\nкакие периоды сравниваем',458,200);
const d=er('Состав исследования','analytics.run_batch\nPK / FK analysis_run_id\nPK / FK batch_id',458,430);
s.shapes.connect(a,b,{kind:'elbow',fromSide:'bottom',toSide:'top',line:line(C.yellow,2),tail:{type:'triangle'}});
s.shapes.connect(c,d,{kind:'elbow',fromSide:'bottom',toSide:'top',line:line(C.yellow,2),tail:{type:'triangle'}});
s.shapes.add({name:'FK load_batch to run_batch',geometry:'custom',position:pos(356,273,102,230),fill:'none',line:line(C.orange,2),customPaths:[{width:102,height:230,commands:[{moveTo:{x:0,y:0}},{lineTo:{x:54,y:0}},{lineTo:{x:54,y:230}},{lineTo:{x:102,y:230}}]}]});
text(s,'1 → много',64,371,180,27,13,C.muted);text(s,'1 → много',466,371,180,27,13,C.muted);
block(s,'Зачем разделили','События храним один раз.\nНовую версию исследования\nсчитаем без копии исходника.\n\nVIEW — общие правила.\nКэш — быстрое чтение.\nТриггер — допуск публикации.\nML — снимок прошлой истории.',858,200,366,402);
text(s,'Загружено: 16,75 млн событий и 544 687 связей с артистами. SQL воспроизвёл 45 141 переключение.',56,620,1168,32,14,C.muted);
}
// 5. Explain selection and avoid percentages of people.
{
const s=slide('От выбора артиста отсчитываем полные сутки','45 141 эпизод · 2 790 слушателей · поздняя часть истории','Источник: switch-followup.json · cutoff = 22 100 000 относительных секунд',
'В основном сравнении человек сам переключается на артиста. От этого запуска отсчитываем сутки и ищем другой трек того же артиста. Для каждого пользователя оставляем один такой эпизод в относительные сутки. Будущее должно наблюдаться полностью. Проценты считаем от одних и тех же 45 тысяч эпизодов, а не от числа пользователей. Раннюю историю используем для постановки вопроса, позднюю — для проверки.',durations[4]);
block(s,'1. До выбора','История слушателя:\nкого включал сам,\nкак часто возвращался',56,220,350,210);
block(s,'2. Сам выбрал артиста','Начало эпизода.\nНе больше одного эпизода\nна слушателя за сутки',462,220,350,210);
block(s,'3. Следующие 24 часа','Другой трек этого артиста:\nсамостоятельно\nили из рекомендаций',868,220,350,210);
text(s,'Успешная глубина: прослушано строго больше 50% длины трека',56,485,1140,49,24,C.yellow,true);
text(s,'Одновременно смотрим секунды и группы длины: <2 мин · 2–4 мин · ≥4 мин.\nСовпадение времени в пределах 5 секунд не задаёт порядок событий.',56,565,1140,70,17,C.muted);
}
// 6. Main result, native editable chart.
{
const n=sw.switches,v=sw.cumulative_other_track_same_artist;
const s=slide('Сами продолжали слушать артиста чаще','Доля эпизодов, где начался другой его трек к указанному моменту, %','Источник: switch-followup.json · все 45 141 эпизод в знаменателе · группы могут пересекаться',
'Через сутки другой трек выбранного артиста самостоятельно включали в 25,94 процента эпизодов, из рекомендаций — в 7,47 процента. Это накопленные доли с общим знаменателем. В 1365 случаях встретились оба источника. В 81 проценте таких случаев рекомендованное продолжение началось позже самостоятельного; медианный разрыв составил три часа пятьдесят три минуты. Мы знаем время запусков, но не знаем, когда треки показывали.',durations[5]);
chart(s,'line',['За 1 час','За 6 часов','За 24 часа'],[{name:'Включили сами',values:[v.organic_3600s/n,v.organic_21600s/n,v.organic_86400s/n],color:C.orange},{name:'Из рекомендаций',values:[v.rec_3600s/n,v.rec_21600s/n,v.rec_86400s/n],color:C.yellow}],56,205,760,403,{max:.32,labels:true,source:'reports/experiments/switch-followup.json'});
stat(s,'81,25%','рекомендованное продолжение\nначалось позже самостоятельного',895,220,330);
stat(s,'3 ч 53 мин','медианный разрыв между стартами\nв этих эпизодах с обоими источниками',895,427,330);
text(s,'Условная группа: 1 365 эпизодов с обоими источниками. Это наблюдение, а не доказанный сбой выдачи.',56,629,1150,28,12,C.muted);
}
// 7. Burst vs stable taste.
{
const g=bur.groups,a=g.isolated,b=g.regular;
const s=slide('Разовый интерес угасал быстрее устойчивого','После двух разных треков артиста, включённых самим и прослушанных >50% за 6 часов','Источник: artist-bursts.json · полная следующая неделя · история до всплеска — 30 суток',
'Всплеск — человек за шесть часов сам выбрал два разных трека артиста и прослушал больше половины каждого. Если раньше артист почти не встречался, на вторые сутки его самостоятельно слушали в 14 процентах эпизодов; при регулярных возвращениях — в 36 процентах. Различие сохранилось при сравнении внутри слушателя. Это основание учитывать давность и регулярность выбора. Эмоцию человека по логу мы не определяем.',durations[6]);
chart(s,'bar',['Первые сутки','Вторые сутки'],[{name:'Раньше не выбирали артиста',values:[a.organic_day1/a.episodes,a.organic_day2/a.episodes],color:C.orange},{name:'Выбирали в ≥3 разных дня',values:[b.organic_day1/b.episodes,b.organic_day2/b.episodes],color:C.yellow}],56,215,790,405,{max:.75,labels:true,source:'reports/experiments/artist-bursts.json'});
block(s,'Почему важна история','11 303 редких эпизода\n9 416 регулярных эпизодов\n\nВнутри 1 268 слушателей\nразличие сохранилось:\nразовый интерес угасал\nсильнее на 12,39 п. п.',899,220,325,350);
text(s,'Показатель: доля эпизодов с самостоятельным прослушиванием артиста в каждом окне. Это не доля Listen+.',56,630,1160,26,12,C.muted);
}
// 8. Specific monitoring signal; native chart rather than dense screenshot.
{
const s=slide('37-я неделя — точка для разбора','На дашборде отмечаем сочетание двух изменений к предыдущей полной неделе','Источник: dashboard/data.js · недельный мониторинг H1 · относительные недели с якорем 0',
'Жёлтая точка на дашборде отмечает неделю, когда доля самостоятельных первых запусков выросла, а доля глубоких первых прослушиваний рекомендаций снизилась. На 37-й неделе это плюс 2,9 и минус 3,5 процентного пункта. Знаменатели у метрик разные. Это сигнал для аналитика: открыть переходы за следующие сутки и изучить артиста. Недельная сводка сама по себе не доказывает изменения вкуса каждого человека.',durations[7]);
text(s,'Чаще включали сами',58,202,540,33,21,C.orange,true,'Panel heading');
chart(s,'bar',['Неделя 36','Неделя 37'],[{name:'Доля самостоятельных стартов',values:[.32235663082437277,.35125955278799886],color:C.orange}],56,265,535,295,{max:.5,labels:true,legend:false,source:'dashboard/data.js'});
text(s,'Знаменатель: все подходящие первые старты',62,580,535,45,13,C.muted);
text(s,'Реже слушали рекомендации >50%',665,202,555,36,21,C.yellow,true,'Panel heading');
chart(s,'bar',['Неделя 36','Неделя 37'],[{name:'Глубокие рекомендации',values:[.7461157024793389,.7107329842931938],color:C.yellow}],660,265,555,295,{max:1,labels:true,legend:false,source:'dashboard/data.js'});
text(s,'Знаменатель: первые старты из рекомендаций',667,580,555,45,13,C.muted);
}
// 9. Native ML charts with feature ablation and useful separation of tasks.
{
const s=slide('Что помогло точнее предсказывать глубину','Цель модели: пройдёт ли уже начатая рекомендация больше половины трека','Источники: ml-h1.json · catboost-artist-depth.json · retention-features.json · docs/ml.md',
'Логистическая регрессия даёт понятный базовый прогноз, CatBoost улавливает нелинейные связи. Главный сигнал — время от предыдущего запуска любого трека до текущего, а не время до следующего трека артиста. Добавление самостоятельной истории именно этого артиста дало небольшой дополнительный прирост на отдельной широкой выборке. Для удержания помогла недельная активность, но свежие самостоятельные выборы убедительного выигрыша не дали. Качество прогноза не равно росту прослушиваний.',durations[8]);
text(s,'Ошибка вероятности глубины · меньше — лучше',56,197,710,35,18,C.fg,true,'Panel heading');
chart(s,'bar',['Средняя доля','Логрег: история','CatBoost: история','CatBoost без интервала'],[{name:'Средняя квадратичная ошибка',values:[.197537,.09167,.06111,.199261],color:C.orange}],56,266,700,311,{max:.25,fmt:'0.000',labels:true,legend:false,source:'reports/experiments/ml-h1.json'});
text(s,'Поздний тест: 20 160 рекомендаций. ROC AUC CatBoost: 0,948.',63,600,730,30,13,C.muted);
block(s,'Польза истории артиста','Сам выбирал этого артиста:\nза 24 ч · за 7 дней · давность\n\nОшибка: 0,043738 → 0,043681\nМалый прирост: ≈0,13%\nОтдельный тест:\n465 672 события',857,200,367,310,16);
text(s,'Только прошлые события.\nВсплеск и регулярность —\nкандидаты следующего опыта.',876,531,335,92,17,C.yellow);
}
// 10. Product scenario, no counterfactual claim.
{
const s=slide('Следующий шаг — проверить один ранний слот','После самостоятельного выбора артиста поднять один другой его трек в топ-3','Источник: artist-slot.json · 21 400 пользовательских дней · A/B ещё не проводили',
'Предлагаем A/B-тест: после самостоятельного выбора артиста поднять один другой его трек в ближайшую тройку. Главная метрика — доля участников, которые за сутки прослушали больше половины другого его трека из рекомендаций. В исторической симуляции присутствие свежего артиста выросло с 8,47 до 22,71 процента списков. Прирост глубины не установлен: интервал включает ноль. Нужны случайное распределение пользователей и журнал показов.',durations[9]);
text(s,'Списки со свежим артистом, %',56,200,680,36,21,C.fg,true,'Panel heading');
chart(s,'bar',['Исходный список','Один ранний слот'],[{name:'Есть свежий артист',values:[1812/21400,4861/21400],color:C.yellow}],56,267,680,306,{max:.30,fmt:'0.00%',labels:true,legend:false,source:'reports/experiments/artist-slot.json'});
block(s,'Что ещё не доказано','Изменение глубины:\n+0,008 п. п.\nУбедительного прироста нет.\n\nБолее точный прогноз\nещё не доказывает рост\nпрослушиваний от нового слота.',853,210,371,325);
text(s,'Главная метрика A/B: доля всех участников с успешным продолжением за 24 часа.',56,605,1150,35,18,C.orange,true);
}
// 11. Dashboard actual screenshot + QR, support demo and research answer.
{
const s=slide('Разбираем сигнал в дашборде и проверяем причину','Для продуктового аналитика: неделя → следующие сутки → история выбранного артиста','Демо: dianka678.github.io/yambda-datathon-final · скриншот от 7 декабря 2026',
'В дашборде аналитик выбирает отмеченную неделю, смотрит следующие запуски и регулярность возвращений к артисту. Наш ответ: самостоятельное продолжение артиста встречается чаще рекомендованного, а разовый интерес быстрее угасает. Это подсказывает, где проверять более гибкие рекомендации. Ограничение: у нас нет показов, состояния алгоритма и сведений об эмоциях. Реальный эффект раннего слота проверит эксперимент.',durations[10]);
image(s,'presentation/assets/dashboard-week37-point.png',56,191,835,420,'Скриншот дашборда с выбранной 37-й неделей');
rect(s,969,201,229,229,'#FFFFFF');image(s,'presentation/assets/dashboard-qr.svg',979,211,209,209,'QR-код на дашборд, 37-я неделя');
const link=text(s,'Открыть дашборд',942,462,284,45,21,C.yellow,true);link.hyperlink={uri:dash,isExternal:true};
text(s,'QR ведёт на 37-ю неделю\nГрафики интерактивны',942,523,284,70,16,C.muted);
text(s,'Вывод: сами продолжали чаще; разовый интерес угасал быстрее. Эффект раннего слота проверит A/B.',56,630,1168,28,14,C.muted);
}
// Dedicated answer after the dashboard demo; appendices follow it.
{
const s=slide('Выбор артиста — полезный сигнал для адаптации','Сами продолжали артиста чаще; длительность интереса зависела от прошлых возвращений','Источники: switch-followup.json · artist-bursts.json · artist-slot.json',
'Наш ответ: в наблюдаемой истории продолжение выбранного артиста чаще начиналось самостоятельно, а не из рекомендаций. При этом разовый интерес угасал быстрее регулярного. Значит, для проверки более гибкой выдачи важны свежий выбор и частота возвращений к артисту. Мы нашли основания для эксперимента, но скорость самого алгоритма и прирост прослушиваний по этим логам не установили.',durations[11]);
block(s,'Что увидели','За сутки другой трек артиста:\n25,9% эпизодов — сами\n7,5% — из рекомендаций\n\nОбщий знаменатель:\n45 141 эпизод.',56,217,350,330);
block(s,'Почему важна история','Разовый всплеск\nугасал быстрее.\n\nЕсли человек возвращался\nк артисту в разные дни,\nинтерес сохранялся дольше.',462,217,350,330);
block(s,'Что проверим','Один ранний слот\nдля другого трека артиста.\n\nВес выбора зависит\nот давности и частоты\nвозвращений.',868,217,350,330);
text(s,'Запуски не показывают момент выдачи. Поможет ли изменение рекомендаций — измерит A/B-тест.',56,605,1168,50,17,C.yellow);
}
// Appendix 13. Criteria coverage with concrete artifacts.
{
const s=slide('Приложение · где выполнены критерии','Основное выступление — слайды 1–12, технические детали — дальше','Полная документация: reports/full-research-report.md · docs/database.md · docs/ml.md',
'Этот слайд служит навигацией по критериям задания и материалам проверки. Подробные фильтры, версии, запросы и ограничения доступны по ссылкам в заметках.');
const rows=[['Вопрос исследования','1, 5–7, 12','Что происходит после самостоятельного выбора артиста'],['EDA и качество','2–3, 14','Все строки, точные копии, пропуски и края распределения'],['База данных','4, 15, 23','Загруженная PostgreSQL, ключи, VIEW, кэш и публикация'],['Расчёты и выводы','5–8, 17, 22','Общие знаменатели, полное будущее, проверки внутри слушателя'],['Дашборд','8, 11, 18','Аудитория, сигнал недели и переходы за сутки'],['ML','9, 16, 19, 24','Цели, признаки, подготовка, временной тест и ограничения'],['Документация и защита','Все слайды','Источники и пояснения в заметках каждого слайда']];
rows[0][0]='Вопрос исследования';
const tb=s.tables.add({rows:rows.length,columns:3,left:56,top:192,width:1168,height:427,columnWidths:[300,150,718],values:rows});
tb.borders.assign(line(C.bg,3));
rows.forEach((r,i)=>r.forEach((_,j)=>{const c=tb.getCell(i,j);c.fill=i%2?C.bg:C.panel;c.text.style={...style(14.5,j===0?C.yellow:C.muted,j===0),insets:12,wrap:'word'};}));
}
// 13. EDA decisions and engineered fields.
{
const s=slide('Приложение · края распределения и новые поля','Непривычные значения сохраняем, если формат допускает их смысл','Источники: full-profile.json · docs/database.md · sql/analysis/003_pair_listens_and_depth.sql',
'Статистический хвост не удаляем автоматически. Значения выше ста процентов отражают повтор частей. Секунды оцениваем по длине и проценту. Счётчики пары нужны для анализа повторений и разделяются по источнику. Итоговые счётчики всей истории нельзя использовать как признаки прошлого.');
block(s,'Длительность трека','5–2 495 секунд\n<30 с: 26 579 прослушиваний\n>10 мин: 134 487\n\nСравниваем группы длины,\nне удаляем длинные треки.',56,205,350,365);
block(s,'Добавлено для анализа','is_listen_plus: процент >50\nplayed_seconds_est\nlength_segment\n\nСчётчики uid + item_id:\nвсего / organic / рекомендации',462,205,350,365);
block(s,'Важные ограничения','Идентификатор — связь,\nего величина не признак.\n\nСчётчик за всю историю\nне идёт в прошлый прогноз.\nДля ML считаем до события.',868,205,350,365);
text(s,'Для глубины первого старта: сначала минимум времени пары, затем пригодность; неоднозначные пары — отдельно.',56,608,1160,35,15,C.muted);
}
// 14. SQL and optimization, query is literal editable text.
{
const s=slide('Приложение · как данные доходят до дашборда','Тяжёлый пересчёт выполняется при выпуске новой версии, фильтр читает готовый результат','Источники: sql/demo/001_schema.sql · docs/dashboard-defense-technical.md',
'COPY FROM STDIN загружает фиксированный формат. SQL VIEW содержат правила очистки и метрик. REFRESH обновляет материализованные представления. Индексы ускоряют чтение по версии анализа и срезам. Триггер публикации проверяет полноту и корректность агрегатов, а не пересчитывает весь файл на каждую строку. Дашборд и ML используют учётные записи только для чтения.');
block(s,'1. Загрузка и подготовка','COPY FROM STDIN\nнеизменяемый исходник\nаналитические VIEW\nиндексы по ключам и времени',56,200,350,230);
block(s,'2. Выпуск версии','bi.h1_kpi / bi.h1_weekly\nbi.track_week_kpi_cache\nпакетный REFRESH\nтриггер guard_h1_release',462,200,350,230);
block(s,'3. Чтение','SQL → проверенный экспорт\nагрегатов для сайта\n\nML VIEW → Parquet → Python\nпаролей в браузере нет',868,200,350,230);
text(s,'Пример чтения витрины',56,468,900,35,20,C.yellow,true,'Panel heading');
text(s,'SELECT * FROM bi.h1_dashboard\nWHERE analysis_run_id = %s AND period_key = %s;',56,522,1160,88,19);
text(s,'%s — связанные параметры драйвера. Имена столбцов выбираются из разрешённых шаблонов.',56,621,1160,28,13,C.muted);
}
// 15. ML architecture, missing feature distinction.
{
const s=slide('Приложение · архитектура и подготовка моделей','Ни одного признака из событий после момента прогноза','Источники: docs/ml.md · ml-h1.json · ml/train_h1.py',
'Данные делим по времени: обучение, валидация и поздний тест. Логрег: log1p для счётчиков и интервала, медиана обучения для пропусков, индикатор пропуска, масштабирование. CatBoost работает с исходной шкалой и NaN. Процент текущего прослушивания — только метка. Ключевой интервал рассчитан до начала текущего трека, но перед промышленным внедрением надо проверить его доступность в журнале.');
block(s,'Признаки до запуска','Запуски пользователя за 30 д.\nЗапуски трека за 30 д.\nВремя от предыдущего старта\n\nДополнительно: активность\n1/7 д., organic-доля, артист',56,205,350,350);
block(s,'Два подхода','Логрег:\nlog1p → медиана + флаг\n→ StandardScaler → вероятность\n\nCatBoost:\nNaN → деревья → вероятность',462,205,350,350);
block(s,'Как проверяем','55 776 обучение\n14 917 валидация\n20 160 поздний тест\n\nОшибка: среднее (p − y)²\ny=1, если процент >50',868,205,350,350);
text(s,'Самостоятельный выбор артиста: давность, наличие за 24 ч / 7 д. Проверка на отдельной широкой когорте.',56,605,1168,48,15,C.muted);
}
// 16. Hypotheses and limits, source-backed.
{
const s=slide('Приложение · что проверили и что узнали','Результаты экспериментов, которые привели к сценарию одного раннего слота','Источники: full-research-report.md · activity-hypothesis.json · length-feedback.json · artist-slot.json',
'H1 показала различие между источниками, H4 уточнила чтение процентов через длительность, H16 выделила историю артиста. Основное исследование переключений показало разрыв между самостоятельным и рекомендованным продолжением. Всплески добавили необходимость учитывать регулярность. H19 остаётся сценарием A/B, а не подтверждённым ростом продукта.');
const rows=[['Сравнили глубину\nпо источникам','Больше половины слушали в 74,3% первых рекомендованных стартов\nи в 50,6% самостоятельных. Это связь, а не эффект алгоритма.'],['Учли длину трека','Одинаковый процент скрывает разное время прослушивания.\nПоэтому добавили секунды и три группы длины.'],['Проверили историю\nвыбранного артиста','У знакомых артистов доля глубоких прослушиваний выше на 2,30 п. п.\nпри сравнении внутри слушателя и сопоставимой длины.'],['Посмотрели возврат\nк тому же треку','За неделю возвращались чаще после >100%: 34,0% против 18,2%\nпосле ровно 100%. Причинный эффект не проверяли.'],['Проследили интерес\nк артисту','Сами продолжали чаще; разовый всплеск на вторые сутки\nугасал быстрее интереса к регулярно выбранному артисту.'],['Симулировали один\nранний слот','Свежий артист чаще попадал в список: 8,47% → 22,71%.\nПрирост глубины не доказан. Нужен A/B-тест.']];
const tb=s.tables.add({rows:rows.length,columns:2,left:56,top:197,width:1168,height:414,columnWidths:[310,858],values:rows});tb.borders.assign(line(C.bg,3));
rows.forEach((r,i)=>r.forEach((_,j)=>{const c=tb.getCell(i,j);c.fill=i%2?C.bg:C.panel;c.text.style={...style(14.5,j===0?C.yellow:C.fg,j===0),insets:12,wrap:'word'};}));
}

// 17. Extra requested dashboard screenshots.
{
const s=slide('Приложение · что включали следующим','Следующий старт за 24 часа: источник, тот же трек, тот же артист или другой','Источник: опубликованный дашборд · #transition · скриншот от 7 декабря 2026',
'Скриншот нужен для демонстрации интерфейса. Фильтры меняют источник исходного и следующего старта. Переход к тому же артисту здесь относится к первому следующему запуску за сутки, а не к целой неделе. Основной накопленный результат за сутки представлен отдельно на слайде 6.');
image(s,'presentation/assets/dashboard-transition.png',56,185,1168,441,'Переходы к следующему старту за 24 часа');
}
// 18. Fact-versus-model, read actual dashboard export.
{
const t=diag.retention;
const s=slide('Приложение · прогноз возврата и реальные данные','Доля эпизодов, после которых музыку снова включили на следующие сутки, %','Источник: dashboard/model-data.js · retention-features.json · отдельная задача удержания',
'Это модель удержания, а не модель глубины. Линия факта показывает, у какой доли эпизодов пользователь снова включил музыку на следующие сутки. Другие линии — средние вероятности прогноза по тем же эпизодам. Недельная активность улучшила ошибку, свежий organic убедительного дополнительного улучшения не дал.');
if(t?.weeks){const w=t.weeks;chart(s,'line',w.map(r=>String(r.week)),[{name:'Факт',values:w.map(r=>r.actual_pct/100),color:C.fg},{name:'С недельной активностью',values:w.map(r=>r.with_pct/100),color:C.yellow},{name:'Без недельной активности',values:w.map(r=>r.without_pct/100),color:C.orange}],56,205,1168,375,{min:.65,max:.85,source:'dashboard/model-data.js retention.weeks'});}
else image(s,'presentation/assets/dashboard-retention.png',56,185,770,425,'Раздел моделей дашборда');
text(s,'Ошибка вероятности: 0,17978 → 0,15990 после добавления недельной активности.\nСвежие самостоятельные выборы за 1 и 6 ч: убедительного дополнительного выигрыша нет.',56,595,1168,55,16,C.muted);
}
// 19. Model screenshot remains separate from analytical charts.
{
const s=slide('Приложение · модели в рабочем дашборде','Метрики, прогноз и факт · отдельные цели глубины и возврата','Источник: опубликованный дашборд · #retention · скриншот от 7 декабря 2026',
'Раздел позволяет сравнить прогноз с реальными поздними данными. Графики модели не показывают, сколько прослушиваний добавит изменение рекомендаций. Это можно измерить только после применения политики в эксперименте.');
image(s,'presentation/assets/dashboard-retention.png',56,184,1000,440,'Скриншот раздела моделей');
rect(s,1090,240,134,134,'#FFFFFF');image(s,'presentation/assets/dashboard-qr.svg',1097,247,120,120,'QR на дашборд');
}
// 20. Sources and careful final claims.
{
const s=slide('Приложение · материалы для проверки','Каждый существенный результат связан с агрегатом, SQL или кодом','Репозиторий: github.com/Dianka678/yambda-datathon-final',
'В репозитории есть полный отчёт, исходные агрегаты, описание ML, SQL и схема базы. Первичные пользовательские события и пароли не публикуются. В заметках слайдов сохранены источники и определения.');
const links=[['Полное исследование','reports/full-research-report.md'],['Описание ML и признаки','docs/ml.md'],['База и SQL дашборда','docs/dashboard-defense-technical.md'],['Схема БД с ключами','presentation/database-clear.png']];
links.forEach(([label,url],i)=>{const a=text(s,label,56,211+i*78,850,45,25,C.yellow,true);a.hyperlink={uri:base+url,isExternal:true};});
text(s,'Не утверждаем: эмоцию слушателя, момент показа, изменение алгоритма\nили причинный рост глубины после раннего слота. Для этого нужен A/B-тест.',56,563,1150,78,19,C.muted);
}

// 21. Duration experiment, both measurement units and exact shared source.
{
const ld=(await load('length-feedback')).length_depth;
const keys=['lt120','120_to_lt240','ge240'],cats=['Меньше 2 мин','От 2 до 4 мин','От 4 мин'];
const s=slide('Приложение · процент и секунды дают разную картину','Поэтому сравниваем глубину внутри групп длины и показываем обе единицы','Источник: length-feedback.json · отдельная когорта 2 037 слушателей · первые пригодные прослушивания',
'В опыте с длиной трека доля глубоких прослушиваний рекомендаций снижается от коротких к длинным. Но медианное время в секундах растёт. Значит, один порог в процентах не описывает всю ценность прослушивания. Медиана — время, меньше которого слушали в половине событий и больше которого в другой половине. Добавили played_seconds_est и length_segment, оставив исходный процент.');
text(s,'Прослушали >50% трека, %',56,195,550,35,20,C.fg,true,'Panel heading');
chart(s,'bar',cats,[{name:'Рекомендации',color:C.yellow,values:keys.map(k=>ld['recommendation_'+k].listen_plus/ld['recommendation_'+k].pairs)},{name:'Выбрали сами',color:C.orange,values:keys.map(k=>ld['organic_'+k].listen_plus/ld['organic_'+k].pairs)}],56,254,555,300,{max:.85,labels:true,source:'reports/experiments/length-feedback.json length_depth: listen_plus / pairs'});
text(s,'Медиана времени прослушивания, с',663,195,560,35,20,C.fg,true,'Panel heading');
chart(s,'bar',cats,[{name:'Рекомендации',color:C.yellow,values:keys.map(k=>ld['recommendation_'+k].estimated_seconds_x100.median/100)},{name:'Выбрали сами',color:C.orange,values:keys.map(k=>ld['organic_'+k].estimated_seconds_x100.median/100)}],660,254,564,300,{max:300,fmt:'0',labels:true,source:'reports/experiments/length-feedback.json length_depth.estimated_seconds_x100.median / 100'});
text(s,'Вывод: на длинном треке человек может слушать больше секунд, но реже пересекать порог 50%.\nВ БД храним исходный процент, оценку секунд и группу длины — метрики дополняют друг друга.',56,587,1168,67,16,C.muted);
}
// 22. Why each analytical mart was added; source rows remain unchanged.
{
const s=slide('Приложение · какие поля добавили в витрины','Не меняли исходные события: подготовили удобные представления для повторных расчётов','Источники: sql/analysis/001_event_marts.sql · 002_weekly_cache.sql · 003_pair_listens_and_depth.sql',
'Счётчики пары пользователь–трек показывают повторения и их источник. Витрина глубины по длине даёт процент и оценку секунд. Недельная витрина трека считает каждую реакцию отдельно, потому что отмена лайка не равна дизлайку. Баланс событий не доказывает текущий статус лайка. Время — секунды, поэтому относительная неделя считается делением на 604800, без дополнительного умножения на пять.');
block(s,'Повторы одной пары','analytics.pair_listen_counts\n\nn_listens — всего\nn_organic — выбраны сами\nn_recommendation — из выдачи\n\nЗачем: отличить знакомство\nс треком от возвращения.',56,200,350,390,15);
block(s,'Глубина и длина','analytics.first_listen_\ndepth_by_length\n\nlength_segment — группа длины\nмедиана процента и секунд\nn_events / n_listen_plus\n\nЗачем: сравнивать\nсопоставимые треки.',462,200,350,390,15);
block(s,'Реакции за неделю','bi.track_week_kpi\n\nn_like_events / n_unlike_events\nn_dislike_events\nn_undislike_events\nn_played_zero\nn_played_above_100\n\nЗачем: видеть крайние исходы\nи не смешивать отмены.',868,200,350,390,15);
text(s,'Одинаковую пару и время учитываем по правилам VIEW. Баланс лайков — баланс событий, не состояние кнопки.',56,617,1168,35,13,C.muted);
}


// Feature correlations: original numeric snapshot, not model importance.
{
const cor=diag.depth.correlations.rows;
const s=slide('Приложение · какие признаки связаны между собой','Модель глубины · корреляция между признаками не доказывает их пользу для прогноза','Источник: dashboard/model-data.js · depth.correlations · ml-h1.json · поздний тест',
'Недельная и месячная активность сильно связаны: 0,81. Самостоятельные и все старты за месяц тоже связаны: 0,63. Это частично повторяющаяся информация, поэтому больше похожих счётчиков не обязательно улучшает модель. Интервал между стартами почти не связан с месячным числом запусков: минус 0,02. Его пользу установили отдельной проверкой с удалением признака: ошибка выросла с 0,061 до 0,199. Речь о времени от предыдущего старта любого трека, не о будущем прослушивании того же артиста.');
chart(s,'bar',['Активность за\n7 и 30 дней','Самостоятельные\nи все старты за 30 д.'],[{name:'Коэффициент связи',color:C.yellow,values:[cor[2][3].rho,cor[4][3].rho]}],56,228,760,340,{max:1,min:0,fmt:'0.00',labels:true,legend:false,source:'dashboard/model-data.js depth.correlations: [2][3], [4][3]'});
block(s,'Что поняли','Счётчики активности\nчастично повторяют сигнал.\n\nИнтервал и активность:\n−0,02 — почти не связаны.\n\nБез интервала ошибка\nвыросла: 0,061 → 0,199.',877,207,347,365);
text(s,'Ближе к 1 — чаще растут вместе. Около 0 — выраженной связи не видно.\n20 160 событий; для интервала — 20 158. Интервал относится к любому предыдущему треку.',56,603,1168,55,14,C.muted);
}

// Link the research finding to tested features; distinguish prediction from policy effect.
{
const s=slide('Приложение · как исследование помогло модели','Проверили, даёт ли самостоятельная история именно этого артиста пользу прогнозу глубины','Источники: catboost-artist-depth.json · docs/ml.md · отдельный поздний тест 465 672 событий',
'Из исследования взяли сигнал: человек сам выбирал артиста. Из строго прошлой истории добавили три признака: наличие такого выбора за 24 часа, наличие за семь дней и время от последнего такого выбора. Текущий процент прослушивания оставили только целью. На широкой поздней выборке ошибка прогноза снизилась с 0,043738 до 0,043681, примерно на 0,13 процента. ROC AUC почти не изменился. Это небольшой выигрыш качества прогноза, а не доказанный рост прослушиваний. Регулярность интереса в разные дни пока остаётся кандидатом следующего опыта.');
block(s,'Наблюдение','После самостоятельного\nвыбора артиста люди\nпродолжали его слушать.\n\nРешили проверить, поможет ли\nэта история предсказать\nглубину новой рекомендации.',56,208,350,330,16);
block(s,'Признаки CatBoost','Выбирал этого артиста сам:\nза последние 24 часа\nза последние 7 дней\n\nСколько времени прошло\nот последнего такого выбора.\nВсё — до текущего запуска.',462,208,350,330,16);
block(s,'Результат','Ошибка вероятности:\n0,043738 → 0,043681\nснижение примерно на 0,13%\n\nROC AUC ≈ 0,98\nпрактически не изменился.\nПрирост небольшой.',868,208,350,330,16);
text(s,'Вывод: признаки из исследования немного улучшили прогноз глубины.\nРегулярность возвращений — следующий кандидат. Помогает ли сам ранний слот — проверит A/B.',56,591,1168,65,17,C.yellow);
}
// Save talk and provenance; export a candidate before validation.
await fs.writeFile('presentation/yambda-five-minute-script.md','# Выступление на 5 минут\n\nОсновная часть — слайды 1–12. Приложение используется для ответов.\n\n'+notes.map((n,i)=>`## ${i+1}. ${n.title}${n.seconds?' · '+n.seconds+' с':''}\n\n${n.talk}\n\nИсточник: ${n.source}\n`).join('\n'),'utf8');
await fs.writeFile(path.join(out,'chart-sources.json'),JSON.stringify(sources,null,2));
const candidate=path.join(out,'candidate.pptx');await (await PresentationFile.exportPptx(ppt)).save(candidate);
console.log('CANDIDATE '+candidate);
for(let i=0;i<ppt.slides.items.length;i++){const blob=await ppt.export({slide:ppt.slides.items[i],format:'png',scale:1});await fs.writeFile(path.join(out,`slide-${String(i+1).padStart(2,'0')}.png`),new Uint8Array(await blob.arrayBuffer()));console.log('RENDER '+(i+1));}
if(process.env.YAMBDA_FINALIZE==='1'){
 // Source keys are chart1.xml ... chartN.xml in presentation order.
 const sourceMap={};Object.values(sources).forEach((v,i)=>sourceMap[`ppt/slides/charts/chart${i+1}.xml`]=v);
 const result=await finalizePresentation({workspaceDir:root,candidatePath:candidate,finalPath:path.resolve(root,process.env.YAMBDA_OUTPUT_PPTX||'presentation/yambda-five-minute-editable.pptx'),
 pythonExecutable:process.env.RUNTIME_PYTHON||path.join(process.env.USERPROFILE,'.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'),
 integrityValidatorPath:path.join(skill,'container_tools/inspect_presentation_package_integrity.py'),layoutValidatorPath:path.join(skill,'container_tools/inspect_presentation_layout_geometry.py'),
 layoutArgs:['--expected-slide-size-emu','12192000,6858000','--validate-bullet-geometry','--require-native-table-slide','13','--require-native-table-slide','17'],fontPolicy:{basis:'design',families:['Arial']},
 requiredNativeChartOwnerSlides:[...new Set(chartSlides)],requiredNativeTableOwnerSlides:[13,17],materializeLiteralChartWorkbooks:true,chartSources:sourceMap,verifyArtifactToolImport:true,receiptPath:path.join(out,`validation-${Date.now()}.json`)});console.log(JSON.stringify({finalPath:result.finalPath,slides:ppt.slides.items.length,charts:Object.keys(sources).length}));
}
process.exit(0);
