// Picks the first provider for each request, using Provider A's share written by Sentinel.
import fs from 'fs';

function pick(r) {
    var share = 100;   // no file yet: behave as if there were no breaker
    try {
        share = Number(fs.readFileSync('/breaker/share'));
    } catch (e) {}
    return parseInt(r.variables.request_id.slice(0, 8), 16) % 100 < share ? 'a' : 'b';
}

export default { pick };
