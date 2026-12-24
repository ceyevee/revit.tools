// Renders each icon symbol in icon-source.html to a 96x96 transparent PNG (cloud only, needs Playwright).
// Usage: node assets/icons/render_icons.js [out-dir]   (default: /tmp/ci-icons)
const path = require('path');
const fs = require('fs');
const {chromium} = require('playwright');
const ids = ['grooved', 'weld', 'zoom', 'swap', 'renum', 'assy', 'neigh', 'dev', 'test', 'inv', 'snap', 'ptrap', 'disposal', 'shower', 'uiprev'];
(async () => {
  const out = process.argv[2] || '/tmp/ci-icons';
  fs.mkdirSync(out, {recursive: true});
  const b = await chromium.launch();
  const p = await b.newPage({deviceScaleFactor: 1});
  await p.goto('file://' + path.join(__dirname, 'icon-source.html'));
  await p.evaluate((ids) => {
    document.body.innerHTML = document.body.innerHTML.split('<h1>')[0] + ids.map(i =>
      `<svg id="o-${i}" width="96" height="96" style="display:block"><use href="#i-${i}"/></svg>`).join('');
    document.body.style.padding = '0';
    document.body.style.background = 'transparent';
  }, ids);
  for (const i of ids) {
    await p.locator('#o-' + i).screenshot({path: path.join(out, i + '.png'), omitBackground: true});
  }
  await b.close();
  console.log('wrote ' + ids.length + ' icons to ' + out);
})();
