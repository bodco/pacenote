# PB-423 dev r7 (26.12): criterion 3. Busy loop on every logical core, then cargo test of the shell 5 times in a
# row on this worktree (after npm run line:dev). Self-terminating load. Log: runs/pb423-r7-dev-loaded.log
import multiprocessing as mp, os, subprocess, sys, time, datetime

WT = os.path.dirname(os.path.abspath(__file__))
TEAM = os.path.join(os.path.dirname(os.path.dirname(WT)), 'team')
APP = os.path.join(WT, 'win', 'app')
LOG = os.path.join(TEAM, 'runs', 'pb423-r7-dev-loaded.log')
DEADLINE_S = 30 * 60


def burn(until):
    x = 0
    while time.time() < until:
        x += 1


def log(msg):
    line = '%s %s' % (datetime.datetime.now().strftime('%H:%M:%S'), msg)
    print(line, flush=True)
    with open(LOG, 'a', encoding='utf-8', newline='') as f:
        f.write(line + '\n')


if __name__ == '__main__':
    env = dict(os.environ)
    env['CARGO_TARGET_DIR'] = os.path.join(os.environ['LOCALAPPDATA'], 'pacenote-gate',
                                           'PB-423-win-perf-test-cpu-time', 'cargo-target')
    r = subprocess.run('npm run line:dev', cwd=APP, shell=True, capture_output=True, text=True, env=env)
    log('line:dev rc=%d' % r.returncode)
    r = subprocess.run('cargo test --manifest-path src-tauri/Cargo.toml --no-run', cwd=APP, shell=True,
                       capture_output=True, text=True, env=env)
    log('build rc=%d' % r.returncode)
    until = time.time() + DEADLINE_S
    n = os.cpu_count()
    procs = [mp.Process(target=burn, args=(until,), daemon=True) for _ in range(n)]
    for p in procs:
        p.start()
    time.sleep(2)
    log('load start: %d busy processes (logical cores %d)' % (len(procs), n))
    for i in range(1, 6):
        t0 = time.time()
        alive = sum(p.is_alive() for p in procs)
        r = subprocess.run('cargo test --manifest-path src-tauri/Cargo.toml -- --show-output', cwd=APP, shell=True,
                           capture_output=True, text=True, env=env, encoding='utf-8', errors='replace')
        txt = r.stdout + r.stderr
        keep = [l for l in txt.splitlines() if 'test result:' in l or 'one reading' in l or 'processes in one' in l
                or 'CPU per reading' in l or 'panicked' in l or ' FAILED' in l or 'cpu ' in l]
        log('run %d: cargo test rc=%d, %d s, burners alive at start %d, at end %d'
            % (i, r.returncode, round(time.time() - t0), alive, sum(p.is_alive() for p in procs)))
        for l in keep:
            log('   ' + l)
    for p in procs:
        p.terminate()
    log('load end')
