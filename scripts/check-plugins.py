"""Prove source independence, not just disabled flags, in disposable projects."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from compose import PLUGINS, ROOT, Hook, compose, emit_hook, load_catalog, read_json


def check_dispatch():
    for hook, reason in [
        (Hook('any_true', '() -> str', ''), 'requires bool'),
        (Hook('first_some', '() -> bool', ''), 'requires Option'),
        (Hook('single', '() -> bool', ''), 'requires a result and fallback'),
        (Hook('broadcast', '() -> bool', ''), 'invalid broadcast'),
        (Hook('collect', '()', ''), 'invalid collect'),
        (Hook('any_true', '() -> bool', '', 'false'), 'only single'),
        (Hook('typo', '()', ''), 'unknown dispatch'),
    ]:
        try:
            emit_hook('test', hook, [])
        except ValueError as error:
            assert reason in str(error), error
        else:
            raise AssertionError(f'Accepted invalid dispatch: {hook}')

    # The fallback must not turn a single bool provider into an any_true query.
    providers = [{'id': key, 'hooks': {'ready': f'ready_{key}'}} for key in ('A', 'B')]
    single = Hook('single', '(a: Agent) -> bool', 'a', 'false')
    assert 'return ready_A(a)' in emit_hook('ready', single, providers[:1])
    try:
        emit_hook('ready', single, providers)
    except ValueError as error:
        assert 'duplicate provider for hook: ready' in str(error), error
    else:
        raise AssertionError('Accepted competing single providers')


def check_bad_manifests():
    # A typo must fail the build, not silently drop e.g. a cleanup hook.
    with tempfile.TemporaryDirectory(prefix='vamp-manifest-') as folder:
        root = Path(folder)
        (root / 'catalog.json').write_text('[{"name":"probe","bit":0}]')
        (root / 'probe').mkdir()
        for invalid, reason in [
            ('"hook":{}', 'unknown fields'),
            ('"hooks":{"retier":"release"}', 'invalid hook'),
            ('"hooks":{}, "hooks":{}', 'duplicate'),
            ('"hooks":{"retire":"one","retire":"two"}', 'duplicate'),
            ('"commands":[{"nmae":"probe"}]', 'unknown fields'),
            ('"commands":[{"name":"probe command"}]', 'invalid command name'),
            ('"commands":[{"name":"probe","description":"Probe"}]', 'command handler'),
            ('"commands":[{"name":"probe","description":"Probe","run":"run","preferences":"rows"}]', 'register preference rows'),
            ('"capabilities":["Typo"]', 'unknown capability'),
            ('"ports":["unavailable"]', 'unknown port'),
            ('"tools":[{"names":["probe"],"matches":"matches"}]', 'specify names'),
            ('"state":{"slot":"First","slot":"Second"}', 'duplicate'),
        ]:
            (root / 'probe/plugin.json').write_text('{"id":"Probe",' + invalid + '}')
            try:
                load_catalog(root)
            except ValueError as error:
                assert reason in str(error), error
            else:
                raise AssertionError('Accepted invalid manifest: ' + invalid)


def host(root, *flags, lines=None, check=True):
    # No ambient credentials or profile. RPC gets a finite stream; CLI gets EOF.
    return subprocess.run(
        [root / 'vamp', '--agent-dir', root / 'profile', '--offline', '--no-approve', *flags],
        env={'HOME': str(root), 'PATH': os.environ['PATH']}, cwd=root, text=True, timeout=10,
        stdin=subprocess.DEVNULL if lines is None else None, input=lines, capture_output=True, check=check)


def check_selection(root, plugins, missing):
    def listing(enabled, *flags):
        output = host(root, '--list-plugins', *flags).stdout.splitlines()
        assert output and output[0] == 'Built-in plugins', output
        expected = [('on' if p['name'] in enabled else 'off', p['name']) for p in plugins]
        assert [tuple(line.split()) for line in output[1:]] == expected, output

    listing([p['name'] for p in plugins if p.get('default', True)])
    listing([], '--minimal')
    if plugins:
        names = [p['name'] for p in plugins]
        listing(names, '--minimal', '--plugin', ','.join(names))
    error = host(root, '--list-plugins', '--plugin', missing, check=False)
    assert error.returncode != 0 and f"Unknown built-in plugin '{missing}'" in error.stderr, error


def rpc(root, flags, requests):
    lines = ''.join(json.dumps(request) + '\n' for request in requests)
    output = host(root, '--mode', 'rpc', '--no-session', *flags, lines=lines).stdout
    events = [json.loads(line) for line in output.splitlines()]
    responses = [e for e in events if e['type'] == 'response']
    assert [e['command'] for e in responses] == [r['type'] for r in requests], events
    assert all(e['success'] for e in responses), events
    return events


def exercise_core(root):
    # No prompt or model required: exercise session state, notifications and reset.
    events = rpc(root, [], [{'type': 'get_commands'}, {'type': 'set_session_name', 'name': 'Core only'},
                            {'type': 'get_state'}, {'type': 'new_session'}, {'type': 'get_state'}])
    data = [e.get('data') for e in events if e['type'] == 'response']
    commands, _, before, _, after = data
    assert commands['commands'] == [], events
    assert before['sessionName'] == 'Core only' and not after.get('sessionName'), events
    assert before['sessionId'] != after['sessionId'] and after['messageCount'] == 0, events
    assert any(e['type'] == 'session_info_changed' and e['name'] == 'Core only' for e in events), events


def exercise_probe(root):
    commands = {'type': 'get_commands'}
    assert rpc(root, ['--minimal'], [commands])[-1]['data']['commands'] == []
    prompt = {'type': 'prompt', 'message': '/probe'}
    events = rpc(root, ['--minimal', '--plugin', 'probe'], [commands, prompt, prompt, {'type': 'new_session'}, prompt])
    listed = next(e['data']['commands'] for e in events if e.get('command') == 'get_commands')
    assert [c['name'] for c in listed] == ['probe'], listed
    assert listed[0]['description'] == 'Count invocations · $HOME', listed
    assert [e['message'] for e in events if e.get('method') == 'notify'] == ['Probe 1', 'Probe 2', 'Probe 1'], events


def exercise_turns(root, case):
    # Reuse the local fake provider; no accounts or external network are needed.
    tests = ROOT / 'tests'
    args = (['-m', 'unittest', 'cli.CliTests.test_turn_with_fragmented_tool_call_and_session_replay']
            if case == 'core' else [tests / 'fixtures' / f'plugin-{case}/turns.py'])
    env = dict(os.environ, VAMPYRE_TEST_BINARY=str(root / 'vamp'), PYTHONPATH=str(tests))
    subprocess.run([sys.executable, '-B', *args], cwd=tests, check=True, env=env, stdin=subprocess.DEVNULL)


def check(case, catalog, removed):
    print('Checking composition: ' + case, flush=True)
    remaining = [p for p in catalog if p['name'] not in removed]
    with tempfile.TemporaryDirectory(prefix='vamp-composition-') as folder:
        root = Path(folder)
        for name in ('package.blood', 'package.lock'):
            shutil.copy2(ROOT / name, root)
        # Blood checks every entry point in the package, not only vamp.main.
        for directory in ('bench', 'examples'):
            for source in (ROOT / directory).rglob('*.blood'):
                target = root / source.relative_to(ROOT)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
        shutil.copytree(ROOT / 'src', root / 'src',
                        ignore=lambda path, _: removed if Path(path) == PLUGINS else ())
        plugins = root / 'src/plugins'
        if case in ('probe', 'companion'):
            # Deliberately reverse bit order relative to catalog order.
            assert not remaining
            for name, bit in [('probe', 31), ('companion', 0)]:
                fixture = ROOT / 'tests/fixtures' / f'plugin-{name}'
                (plugins / name).mkdir()
                shutil.copy2(fixture / 'plugin.blood.in', plugins / name / 'plugin.blood')
                shutil.copy2(fixture / 'plugin.json', plugins / name / 'plugin.json')
                remaining.append({'name': name, 'bit': bit})
                if name == case:
                    break
        (plugins / 'catalog.json').write_text(json.dumps(remaining))
        remaining = load_catalog(plugins)
        (plugins / 'bindings.blood').write_text(compose(remaining))
        blood = os.environ.get('BLOOD', 'blood')
        if '/' in blood:
            blood = str(Path(blood).resolve())
        # The first check initializes the fresh workspace store from package.lock.
        subprocess.run([blood, 'check'], cwd=root, check=True, stdin=subprocess.DEVNULL)
        if case.startswith('only-'):
            return
        subprocess.run([blood, 'build', '--dev', '--frozen'], cwd=root, check=True, stdin=subprocess.DEVNULL)
        missing = removed[0] if case.startswith('without-') else 'missing-plugin'
        check_selection(root, remaining, missing)
        if case in ('core', 'probe', 'companion'):
            exercise_turns(root, case)
        if case == 'core':
            subprocess.run([blood, 'test', '--frozen'], cwd=root, check=True, stdin=subprocess.DEVNULL)
            exercise_core(root)
        elif case in ('probe', 'companion'):
            exercise_probe(root)
        else:
            # Verify startup and teardown with the remaining default subscribers.
            rpc(root, [], [{'type': 'get_state'}, {'type': 'new_session'}, {'type': 'get_state'}])


if __name__ == '__main__':
    catalog = read_json(PLUGINS / 'catalog.json')
    names = [p['name'] for p in catalog]
    cases = {'core': names, 'probe': names, 'companion': names}
    cases.update({f'without-{name}': [name] for name in names})
    # A single plugin can exhaust all arms of a generated match, and has no
    # other providers to accidentally satisfy its private dependencies.
    cases.update({f'only-{name}': [other for other in names if other != name] for name in names})
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', action='append', choices=cases, help='Run only this case (repeatable)')
    args = parser.parse_args()
    check_bad_manifests()
    check_dispatch()
    for case in args.case or cases:
        check(case, catalog, cases[case])
