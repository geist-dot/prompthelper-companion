import {createServer} from 'node:http';
import {readFile} from 'node:fs/promises';
import {pathToFileURL} from 'node:url';
import {resolve} from 'node:path';
const {chromium}=await import(pathToFileURL(resolve(process.env.PLAYWRIGHT_MODULE,'index.mjs')));
const bundle=await readFile('artifacts/prompt-only/explorer-prompts.js','utf8');
const server=createServer((req,res)=>res.end('<!doctype html><body>fixture</body>'));await new Promise(r=>server.listen(0,'127.0.0.1',r));
const browser=await chromium.launch({headless:true,executablePath:process.env.PROMPT_TEST_BROWSER});
try { const page=await browser.newPage(); const errors=[];page.on('pageerror',e=>errors.push(String(e)));await page.goto(`http://127.0.0.1:${server.address().port}`); await page.evaluate(bundle); await page.waitForSelector('[data-code-codex-prompt-profiles]'); await page.evaluate(bundle); const result=await page.evaluate(()=>({panels:document.querySelectorAll('[data-code-codex-prompt-profiles]').length,button:!!document.querySelector('[data-code-codex-prompt-profiles]')?.shadowRoot?.querySelector('button')}));if(result.panels!==1||!result.button||errors.length)throw Error(JSON.stringify({result,errors}));console.log(JSON.stringify({passed:true,...result,errors})); } finally { await browser.close(); await new Promise(r=>server.close(r)); }
