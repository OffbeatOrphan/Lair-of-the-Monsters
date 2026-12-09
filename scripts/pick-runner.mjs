// Where GitHub's test runs go (#765; .github/workflows/pick-runner.yml):
//   curl .../actions/runners | node scripts/pick-runner.mjs   prints "thinkpad=yes" when a runner labelled thinkpad is
//                                                            online (busy or not: a run waits for a slot there), else
//                                                            "thinkpad=no", GitHub's own computers. No answer, an error
//                                                            or no key also says no, so a run is never stuck waiting.
import { readFileSync } from 'node:fs';

let runners = [];
try {
  runners = JSON.parse(readFileSync(0, 'utf8'))?.runners ?? [];
} catch {
  runners = [];
}
const online = Array.isArray(runners) && runners.some(r =>
  r?.status === 'online' && Array.isArray(r.labels) && r.labels.some(l => l?.name === 'thinkpad'));
console.log(`thinkpad=${online ? 'yes' : 'no'}`);
