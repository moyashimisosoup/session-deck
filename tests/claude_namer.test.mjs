import assert from 'node:assert/strict';
import {join} from 'node:path';
import {tmpdir} from 'node:os';
import {test} from 'node:test';
import {launch} from '../scripts/claude_namer.mjs';

const binary = join(tmpdir(), process.platform === 'win32' ? 'claude.exe' : 'claude');
const grant = ['--enable-fixture', 'TEST-001', binary];

test('stays off by default and rejects other work, relative binaries and extra options', () => {
  const never = () => assert.fail('must not resolve a binary, make a directory or spawn');
  const deps = {resolveBinary: never, makeDirectory: never, spawn: never};
  assert.equal(launch([], deps).state, 'off');
  for (const args of [
    ['--enable-fixture', 'APP-001', binary],
    ['--enable-fixture', 'TEST-001', 'claude'],
    [...grant, '--resume', 'existing'],
    [...grant, '--name', 'manual'],
  ]) assert.equal(launch(args, deps).state, 'invalid_target');
});

test('starts a fresh interactive Claude session with the shared title and JST date', () => {
  const cwd = join(tmpdir(), 'one-fixture');
  const calls = [];
  const result = launch(grant, {
    now: new Date('2026-12-10T15:00:00Z'),
    resolveBinary: path => path,
    makeDirectory: () => cwd,
    spawn: (...args) => { calls.push(args); return {status: 0}; },
  });
  assert.deepEqual(calls, [[
    binary, ['--name', '【検収】1211・TEST-001・Claude起動時命名の確認', '--setting-sources', ''],
    {cwd, stdio: 'inherit'},
  ]]);
  assert.deepEqual(result, {state: 'exited', exitCode: 0});
});

test('a process error or interruption is reported without relaunching', () => {
  for (const response of [{error: new Error('fixture error')}, {status: null}, {status: 9}]) {
    let calls = 0;
    const result = launch(grant, {
      resolveBinary: path => path,
      makeDirectory: () => tmpdir(),
      spawn: () => { calls++; return response; },
    });
    assert.equal(calls, 1);
    assert.deepEqual(result, {state: 'launch_failed', exitCode: response.status ?? 1});
  }
});