'use strict';
// Demo-day checklist for the landing copy; text-only, no browser.
const assert=require('node:assert/strict');
const fs=require('fs'),path=require('path');
const html=fs.readFileSync(path.join(__dirname,'../frontend/landing.html'),'utf8');
const text=s=>s.replace(/<[^>]+>/g,' ').replace(/&nbsp;/g,' ').replace(/\s+/g,' ').trim();
const words=s=>text(s).split(' ').filter(w=>/[\p{L}\d]/u.test(w));
const one=re=>{const m=html.match(re);assert(m,'Missing '+re);return m[1];};
const visible=text(html.replace(/<head>[\s\S]*<\/head>/,'').replace(/<script[\s\S]*?<\/script>/g,''));

const title=one(/<h1[^>]*>([\s\S]*?)<\/h1>/);
assert(words(title).length<=8,'Hero title over 8 words');
assert.match(text(title),/^(Сотрудник|Пассажир|Оператор)/,'Hero title must start with a person');
assert(!/BagVision/.test(title),'Hero title must not start with the product');
assert(words(one(/<p class="hero-subtitle">([\s\S]*?)<\/p>/)).length<=15,'Subtitle over 15 words');
const button=words(one(/<a class="button primary"[^>]*>([\s\S]*?)<\/a>/));
assert(button.length<=3&&/^Обсудить$/.test(button[0]),'Hero button: up to 3 words with a verb');
assert.equal(text(one(/<p class="proof-line">([\s\S]*?)<\/p>/)),'Нужная сумка первая в 7 из 8 тестовых запросов.');

assert.equal((one(/<ol class="steps">([\s\S]*?)<\/ol>/).match(/<li>/g)||[]).length,3,'Exactly 3 steps');
assert.match(visible,/Оператору обработки багажа/);assert.match(visible,/Пассажиру/);
assert.match(visible,/30 000 ₽/);assert.match(visible,/4 недели/);assert.match(visible,/Кто платит/);
assert.match(visible,/Ограничения:/);assert.equal(visible.match(/Ограничения/g).length,1,'Limitations stated once');
assert.match(html,/<form id="pilot-form">/);

for(const banned of ['удобн','качествен','надёжн','надежн','прост','современн','инновац','лучш','для всех','пилот'])
 assert(!visible.toLowerCase().includes(banned),'Banned word: '+banned);
for(const removed of ['12 000','в месяц','калькулятор','economics.js','team-form','economy-form','Vercel','Supabase','Руководителю'])
 assert(!html.includes(removed),'Removed content returned: '+removed);
const reading=html.replace(/<head>[\s\S]*<\/head>|<form[\s\S]*?<\/form>|<footer[\s\S]*?<\/footer>|<a class="skip"[^>]*>[^<]*<\/a>/g,'');
const total=words(reading).length;assert(total<=280,'Page too long to read in a minute: '+total+' words');
console.log('OK: landing checklist, '+total+' words outside form and footer');
