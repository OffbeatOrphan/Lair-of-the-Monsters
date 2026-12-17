// Small tests on GitHub (.github/workflows/ci.yml):
//   node scripts/small-test.mjs lane <n> <of>   prints the brain test files lane n of <of> runs;
//                                               the lanes together run every tools/brain/test_*.py once
import { readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

/** Seconds a slow brain test file takes on GitHub (#937's audit); any other counts as OTHER. Only the balance hangs on these. */
const SECONDS = {
  'test_powertest.py': 129,
  'test_versiontest.py': 91,
  'test_cleancopy.py': 84,
};
const OTHER = 1;

function brainTestFiles() {
  return readdirSync(fileURLToPath(new URL('../tools/brain', import.meta.url)))
    .filter(f => /^test_.*\.py$/.test(f))
    .sort();
}

function lane(n, of) {
  const seconds = file => SECONDS[file] ?? OTHER;
  const files = brainTestFiles().sort((a, b) => seconds(b) - seconds(a));
  const lanes = Array.from({ length: of }, () => ({ total: 0, files: [] }));
  for (const file of files) {
    const shortest = lanes.reduce((a, b) => (b.total < a.total ? b : a));
    shortest.files.push(file);
    shortest.total += seconds(file);
  }
  return lanes[n - 1].files;
}

const [command, a, b] = process.argv.slice(2);
if (command === 'lane' && Number.isInteger(+a) && Number.isInteger(+b) && +a >= 1 && +a <= +b) {
  console.log(lane(+a, +b).join(' '));
} else {
  console.error('Usage: small-test.mjs lane <n> <of>');
  process.exit(2);
}
