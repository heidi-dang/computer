import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { createHash } from 'node:crypto';
import path from 'node:path';
const hash = (b) => createHash('sha256').update(b).digest('hex');
const root = process.argv[2] || 'build';
const report = JSON.parse(readFileSync('.cache/elk-worker-size-report.json', 'utf8'));
assert.equal(report.files.length, 8);
const assets = readdirSync(root, { recursive: true, withFileTypes: true })
	.filter((x) => x.isFile())
	.map((x) => path.join(x.parentPath ?? x.path, x.name));
let total = 0;
const seen = new Set();
for (const item of report.files) {
	const source = readFileSync(path.join('src/lib/vendor/elk-worker-chunks', item.file));
	assert.equal(source.length, item.outputBytes);
	assert.ok(source.length <= 1433600);
	const matches = assets
		.filter(
			(x) =>
				path.basename(x).startsWith(item.file.replace(/\.min\.js$/, '') + '-') ||
				path.basename(x).startsWith(item.file.replace(/\.js$/, '') + '.')
		)
		.filter((x) => hash(readFileSync(x)) === hash(source));
	assert.equal(matches.length, 1, `Missing or duplicate distribution asset: ${item.file}`);
	assert.ok(!seen.has(matches[0]));
	seen.add(matches[0]);
	total += source.length;
	console.log(item.file, source.length, hash(source));
}
assert.equal(total, report.finalAggregateBytes);
assert.ok(total <= 1638400);
console.log('Verified distribution bytes:', total);
