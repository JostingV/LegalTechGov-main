// Verifica el render de evidencia no confiable y el escape de fragmentos/documentos.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const sandbox = { window: {}, document: {}, console };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(__dirname, '../../frontend/assets/js/tab-pilot.js'), 'utf8'), sandbox);
const fact = { fragment: '<script>alert(1)</script>', details: { highlight: [0, 8] } };
const quote = sandbox.pFragment(fact);
assert(!quote.includes('<script>'));
assert(quote.includes('&lt;'));
const markup = sandbox.pRuleExplanation({ status: 'NO_EVALUABLE', name: '<img src=x onerror=alert(1)>',
  norm: { found: false, reference: 'Art. 999', articles: [] },
  confidence: { level: 'NO_APLICA', score: 0, reasons: ['Faltan datos'] },
  narrative: [], facts: {}, document_evidence: [] }, 0);
assert(!markup.includes('<img'));
assert(markup.includes('Referencia no recuperada completamente'));
assert(markup.includes('no probabilidad de acierto'));
assert(markup.includes('No hay cálculo'));
const docMarkup = sandbox.pDocuments([{ file: 'scan.pdf', status: 'OCR_REVIEW', pages: 1, total_pages: 1,
  ocr_pages: [1], facts: [{ factor: 'requirement', page: 1, fragment: '<script>error</script>',
    details: { text_source: 'ocr' } }] }]);
assert(docMarkup.includes('Indicios OCR'));
assert(!docMarkup.includes('<script>'));
assert(docMarkup.includes('&lt;script&gt;'));
console.log('9 comprobaciones de render y escape XAI correctas');
