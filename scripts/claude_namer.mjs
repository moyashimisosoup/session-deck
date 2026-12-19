import {spawnSync} from 'node:child_process';
import {realpathSync, mkdtempSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {basename, isAbsolute, join} from 'node:path';
import {pathToFileURL} from 'node:url';
import '../extensions/chatgpt-namer/naming-core.js';

// This registry belongs to the acceptance fixture. No production work is enabled.
const fixture = Object.freeze({workId: 'TEST-001', group: '検収', detail: 'Claude起動時命名の確認'});
const usage = 'Usage: node scripts/claude_namer.mjs --enable-fixture TEST-001 <absolute Claude binary>';

export function launch(args, {
  now = new Date(), spawn = spawnSync, makeDirectory = mkdtempSync, resolveBinary = realpathSync,
} = {}) {
  if (!args.length) return {state: 'off', exitCode: 0};
  const [grant, workId, binary] = args;
  const executable = process.platform === 'win32' ? /^claude\.exe$/i : /^claude$/;
  if (args.length !== 3 || grant !== '--enable-fixture' || workId !== fixture.workId ||
      !executable.test(basename(binary ?? '')) || !isAbsolute(binary)) {
    return {state: 'invalid_target', exitCode: 2};
  }

  const naming = globalThis.SessionDeckNaming;
  const title = naming.generate({...fixture, date: naming.today(now)});
  if (!title) return {state: 'invalid_title', exitCode: 2};

  try {
    const command = resolveBinary(binary);
    const cwd = makeDirectory(join(tmpdir(), 'session-deck-claude-fixture-'));
    const result = spawn(command, ['--name', title, '--setting-sources', ''], {cwd, stdio: 'inherit'});
    if (result.error) return {state: 'launch_failed', exitCode: 1};
    return {
      state: result.status === 0 ? 'exited' : 'launch_failed',
      exitCode: result.status ?? 1,
    };
  } catch {
    return {state: 'launch_failed', exitCode: 1};
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const result = launch(process.argv.slice(2));
  if (result.state === 'off' || result.state === 'invalid_target') console.error(usage);
  if (result.exitCode) console.error(result.state);
  process.exitCode = result.exitCode;
}