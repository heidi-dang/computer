import assert from 'node:assert/strict';
import { test } from 'node:test';
import { precachePaths } from '../src/service-worker/precache.ts';
test('manifest paths normalize, deduplicate and exclude SQL wasm', () => {
  assert.deepEqual(precachePaths(['/a.js', {path:'/a.js'}, {path:'/b.css'}, '/sql-wasm.wasm', {path:'/nested/sql-wasm.wasm'}, '/manifest.json']), ['/a.js','/b.css','/manifest.json']);
});
