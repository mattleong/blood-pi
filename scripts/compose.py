"""Link the trusted native catalog. No plugin discovery or Python at runtime.

Only generate closed sets, tables and direct calls. Implementations, policies,
argument handling and service requirements are checked by Blood, not Python.
"""
import argparse
import json
import re
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
PLUGINS = ROOT / 'src/plugins'

CAPABILITIES = ('CustomUI', 'ToolPreviews', 'RemoteTools', 'ScriptTools', 'Router')


class Hook(NamedTuple):
    policy: str
    signature: str
    args: str
    fallback: str = ''
    plan: str = 'a.config.plugins'
    public: bool = False


HOOKS = {
    'session_ready': Hook('broadcast', '(mut a: Agent, origin: SessionOrigin) needs { Runtime }', 'mut a, origin'),
    'selection_changed': Hook('broadcast', '(mut a: Agent) needs { std.sys.Fs, std.sys.Stdio }', 'mut a'),
    'activate': Hook('broadcast', '(mut a: Agent) needs { Runtime }', 'mut a'),
    'tools': Hook('collect', '(a: Agent, mut tools: Vec<ai.Tool>)', 'a, mut tools'),
    'branch_leaving': Hook('broadcast', '(mut a: Agent) needs { Runtime, Interaction } fails { Problem }', 'mut a'),
    'branch_ready': Hook('broadcast', '(mut a: Agent) needs { Runtime }', 'mut a'),
    'quiesce': Hook('broadcast', '(mut a: Agent, reloading: bool) needs { Runtime }', 'mut a, reloading'),
    'sections': Hook('collect', '(mut a: Agent, model: ai.Model, mut system: ai.System) needs { Runtime }', 'mut a, model, mut system'),
    'turn_inputs': Hook('collect', '(mut a: Agent, mut prompts: Vec<Prompt>) needs { Runtime }', 'mut a, mut prompts'),
    'provider_start': Hook('broadcast', '(a: Agent) needs { Interaction }', 'a'),
    'request_options': Hook('broadcast', '(a: Agent, model: ai.Model, mut transcript: ai.Transcript)', 'a, model, mut transcript'),
    'route': Hook('broadcast', '(a: Agent, model: ai.Model, mut request: http.Request)', 'a, model, mut request'),
    'request_prepared': Hook('broadcast', '(mut a: Agent, model: ai.Model, tier: str)', 'mut a, model, tier'),
    'before_prompt': Hook('broadcast', '(mut a: Agent) needs { Runtime }', 'mut a'),
    'retire': Hook('broadcast', '(mut a: Agent, next: Option<plugins.Plan>, mut keep: PluginState) needs { Runtime }',
                   'mut a, next, mut keep'),
    'watching': Hook('any_true', '(a: Agent) -> bool', 'a'),
    'notices': Hook('collect', '(mut a: Agent, mut notices: Vec<Prompt>) needs { Runtime }', 'mut a, mut notices'),
    'reminder': Hook('first_some', '(a: Agent) -> Option<Prompt> needs { kernel.Services }', 'a'),
    'park': Hook('broadcast', '(mut a: Agent) needs { kernel.Services }', 'mut a'),
    'activity': Hook('collect', '(a: Agent, children: Vec<(str, str)>, mut items: Vec<activity.Item>) needs { Runtime }',
                     'a, children, mut items'),
    'activity_forms': Hook('collect', '(a: Agent, mut items: Vec<activity.Item>) needs { Runtime }', 'a, mut items'),
    'busy': Hook('any_true', '(a: Agent, include_children: bool) -> bool needs { Runtime }', 'a, include_children'),
    'detail': Hook('first_some', '(a: Agent, item: activity.Item) -> Option<activity.Detail> needs { Runtime }', 'a, item'),
    'action': Hook('first_some', '(mut a: Agent, target: activity.Target) -> Option<str> needs { Runtime } fails { Problem }',
                   'mut a, target'),
    'compaction': Hook('first_some', '(mut a: Agent, model: ai.Model, context: Context, checkpoint: Option<u64>, '
                       'instructions: str, tokens: u64) -> Option<CompactionResult> needs { Runtime, Interaction } fails { Problem }',
                       'mut a, model, context, checkpoint, instructions, tokens'),
    'checkpoint': Hook('broadcast', '(a: Agent, model: ai.Model, context: Context, key: Credential, mut transcript: ai.Transcript)',
                       'a, model, context, key, mut transcript'),
    'inherit': Hook('broadcast', '(a: Agent, mut slots: PluginState, speed: openai.Tier)', 'a, mut slots, speed'),
    'speed_mark': Hook('single', '(a: Agent, model: ai.Model) -> str', 'a, model', '""', public=True),
    'routes_badge': Hook('single', '(a: Agent) -> str', 'a', '""', public=True),
    'rename': Hook('broadcast', '(a: Agent, label: str) needs { plugins.Services }', 'a, label'),
    'saved': Hook('broadcast', '(mut state: NativeState, message: ai.Message) needs { plugins.Services }',
                  'mut state, message', plan='state.plan'),
    'drain': Hook('broadcast', '(mut a: Agent, mut last: Option<ai.Assistant>) needs { Runtime, Interaction } fails { Problem }',
                  'mut a, mut last'),
    'idle_watching': Hook('any_true', '(a: Agent) -> bool', 'a'),
    'idle_poll': Hook('broadcast', '(mut a: Agent) needs { Runtime, Interaction } fails { Problem }', 'mut a'),
    'inbox': Hook('collect', '(mut a: Agent, mut notices: Vec<Prompt>) needs { Runtime }', 'mut a, mut notices'),
    'reports': Hook('collect', '(mut a: Agent, mut notices: Vec<Prompt>) needs { Runtime } fails { Problem }', 'mut a, mut notices'),
    'turn_signal': Hook('broadcast', '(state: NativeState, signal: TurnSignal) needs { plugins.Services }',
                        'state, signal', plan='state.plan'),
    'delivery': Hook('broadcast', '(state: NativeState, remote: bool, change: delivery.Update) needs { plugins.Services }',
                     'state, remote, change', plan='state.plan'),
    'observes_reply': Hook('any_true', '(state: NativeState) -> bool', 'state', plan='state.plan'),
    'reply': Hook('broadcast', '(state: NativeState, latest: LatestReply) needs { plugins.Services }',
                  'state, latest', plan='state.plan'),
    'forms_watching': Hook('any_true', '(a: Agent) -> bool', 'a'),
    'form_visible': Hook('any_true', '(a: Agent) -> bool', 'a'),
    'form_failed': Hook('any_true', '(a: Agent) -> bool', 'a'),
    'form_route': Hook('broadcast', '(mut a: Agent) needs { Runtime }', 'mut a'),
    'form': Hook('broadcast', '(mut a: Agent, wait: u64, mount: bool) needs { Runtime, Display } fails { Problem }', 'mut a, wait, mount'),
    'answers': Hook('collect', '(mut a: Agent, mut notices: Vec<Prompt>) needs { Runtime }', 'mut a, mut notices'),
    'connections': Hook('broadcast', '(mut a: Agent, wait: WaitFor, target: str) needs { Runtime, Interaction } fails { Problem }',
                        'mut a, wait, target'),
    'loadout_changed': Hook('broadcast', '(mut a: Agent)', 'mut a'),
    'tool_sources': Hook('collect', '(a: Agent, mut batch: ToolContributions)', 'a, mut batch'),
    'tool_providers': Hook('collect', '(a: Agent, required: Vec<plugins.Capability>, mut tools: Vec<ai.Tool>)',
                           'a, required, mut tools'),
    'tool_guides': Hook('collect', '(a: Agent, mut system: ai.System, mut listed: Set<str>)', 'a, mut system, mut listed'),
    'tool_hints': Hook('collect', '(a: Agent, mut system: ai.System, listed: Set<str>)', 'a, mut system, listed'),
    'radius_server': Hook('broadcast', '(mut a: Agent) needs { App } fails { Problem }', 'mut a'),
    'model_tools': Hook('first_some', '(a: Agent, record: bool) -> Option<Vec<ai.Tool>>', 'a, record'),
    'script_catalog': Hook('first_some', '(a: Agent) -> Option<codemode.Catalog>', 'a'),
    'manage_remote': Hook('broadcast', '(mut a: Agent, args: str) needs { App } fails { Problem }', 'mut a, args'),
    'searchable': Hook('collect', '(a: Agent, only_deferred: bool, mut list: Vec<mcp.Searchable>)', 'a, only_deferred, mut list'),
    'script_spaces': Hook('collect', '(a: Agent, mut catalog: codemode.Catalog)', 'a, mut catalog'),
    'indirect': Hook('any_true', '(a: Agent, name: str) -> bool', 'a, name'),
    'script_only': Hook('any_true', '(a: Agent) -> bool', 'a'),
    'restrict_tools': Hook('broadcast', '(a: Agent, mut selected: Vec<ai.Tool>)', 'a, mut selected'),
    'tool_blocked': Hook('any_true', '(a: Agent, name: str) -> bool', 'a, name'),
    'profiles': Hook('first_some', '(a: Agent) -> Option<ai.Tool>', 'a'),
    'direct_arguments': Hook('any_true', '(a: Agent, name: str, args: std.json.Value) -> bool', 'a, name, args'),

    # These calls have no Agent. Visibility is resolved by the caller or UI settings;
    # shutdown must reach subscribers even after the active plan changes.
    'pending': Hook('any_true', '(ticket: u64) -> bool needs { kernel.Services }', 'ticket', plan=''),
    'style': Hook('broadcast', '(mut p: Panel, cfg: Config, picker: bool, field: str) needs { Interactive } fails { Problem }',
                  'mut p, cfg, picker, field', plan=''),
    'reset_style': Hook('broadcast', '(mut p: Panel, cfg: Config) needs { Runtime }', 'mut p, cfg', plan=''),
    'probe_update': Hook('broadcast', '(mut p: Panel, now: u64) needs { kernel.Services }', 'mut p, now', plan=''),
    'footer_settings': Hook('single', '(cfg: Config) -> chrome.Settings needs { std.sys.Fs, std.sys.Stdio }', 'cfg',
                            'chrome.Settings { enabled: false }', plan='', public=True),
    'composer': Hook('single', '(data: chrome.Footer, s: chrome.Settings, repo: chrome.Repository, theme: tui.Theme, '
                     'size: tui.Size, links: bool, focus: tui.EditorFocus) -> chrome.Composer',
                     'data, s, repo, theme, size, links, focus',
                     'chrome.Composer { width: size.columns }', plan='', public=True),
    'mcp_command': Hook('single', '(paths: Paths, args: Vec<str>) -> u8 needs { Interactive } fails { Problem }', 'paths, args',
                        'fail problem("MCP support is not installed.")', plan=''),
    'shutdown_connections': Hook('broadcast', '() needs { Runtime }', '', plan=''),
}


def unique(label, values):
    seen = set()
    for value in values:
        if value in seen:
            raise ValueError(f'duplicate {label}: {value}')
        seen.add(value)


def read_json(path):
    def distinct(pairs):
        unique(f'{path} key', (key for key, _ in pairs))
        return dict(pairs)
    return json.loads(path.read_text(), object_pairs_hook=distinct)


def literal(value):
    """Blood expands $ in quoted strings; raw strings keep manifest text literal."""
    if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value):
        raise ValueError(f'invalid single-line text: {value!r}')
    if '$' not in value:
        return json.dumps(value, ensure_ascii=False)
    fence = '#'
    while '"' + fence in value:
        fence += '#'
    return f'r{fence}"{value}"{fence}'


def fields(record, allowed, location):
    if not isinstance(record, dict):
        raise ValueError(f'{location}: expected an object')
    unknown = record.keys() - set(allowed.split())
    if unknown:
        raise ValueError(f'{location}: unknown fields {sorted(unknown)}')


class Catalog(list):
    """Keep the chosen root's optional APIs even when the plugin list is empty."""
    def __init__(self, ports):
        super().__init__()
        self.ports = ports


def load_catalog(root=PLUGINS):
    entries = read_json(root / 'catalog.json')
    if not isinstance(entries, list):
        raise ValueError('catalog: expected an array')
    suffix = '.blood.in'
    catalog = Catalog({path.name[:-len(suffix)]: path.read_text()
                       for path in sorted((root / 'ports').glob('*' + suffix))})
    for entry in entries:
        fields(entry, 'name bit', 'catalog')
        name = entry['name']
        if not re.fullmatch(r'[a-z][a-z0-9-]*', name):
            raise ValueError(f'invalid plugin name: {name}')
        p = read_json(root / name / 'plugin.json')
        fields(p, 'id default state meters hooks commands tools services layers workers project_files source '
                  'ports capabilities', name)
        if type(p.get('default', True)) is not bool or type(entry['bit']) is not int:
            raise ValueError(f'{name}: expected a boolean default and an integer bit')
        for field in ('state', 'meters', 'hooks', 'layers', 'workers'):
            if not isinstance(p.get(field, {}), dict):
                raise ValueError(f'{name}: expected {field} to be an object')
        for field in ('commands', 'tools', 'services', 'project_files', 'ports', 'capabilities'):
            if not isinstance(p.get(field, []), list):
                raise ValueError(f'{name}: expected {field} to be an array')
        for field in ('state', 'meters'):
            for slot, ty in p.get(field, {}).items():
                if not re.fullmatch(r'[a-zA-Z_]\w*', slot) or not isinstance(ty, str) or not ty.strip():
                    raise ValueError(f'{name}: invalid {field} slot {slot}')
        for port in p.get('ports', []):
            if not isinstance(port, str) or port not in catalog.ports:
                raise ValueError(f'{name}: unknown port {port}')
        for cap in p.get('capabilities', []):
            if cap not in CAPABILITIES:
                raise ValueError(f'{name}: unknown capability {cap}')
        unique('capability', p.get('capabilities', []))
        for hook, handler in p.get('hooks', {}).items():
            if hook not in HOOKS or not isinstance(handler, str) or not handler:
                raise ValueError(f'{name}: invalid hook {hook}')
        for c in p.get('commands', []):
            fields(c, 'key name description description_const run enabled during options view menu preferences edit_preference', name)
            if ('preferences' in c) != ('edit_preference' in c):
                raise ValueError(f'{name}: register preference rows and editor together')
            if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]*', c.get('name', '')):
                raise ValueError(f'{name}: invalid command name')
            if not re.fullmatch(r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*', c.get('run', '')):
                raise ValueError(f'{name}: missing or invalid command handler')
            if ('description' in c) == ('description_const' in c):
                raise ValueError(f'{name}: specify exactly one command description')
        for t in p.get('tools', []):
            fields(t, 'family names matches call prepare enabled infallible renderer inherit scriptable', name)
            if ('names' in t) == ('matches' in t) or not (
                    t.get('matches') or isinstance(t.get('names'), list) and t['names']):
                raise ValueError(f'{name}: specify names or a dynamic matcher')
            if any(not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', item) for item in t.get('names', [])):
                raise ValueError(f'{name}: invalid tool name')
            if t.get('inherit') not in (None, 'last') or type(t.get('infallible', False)) is not bool:
                raise ValueError(f'{name}: invalid tool policy')
            scriptable = t.get('scriptable', True)
            if type(scriptable) is not bool and not (
                    isinstance(scriptable, str) and re.fullmatch(r'[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*', scriptable)):
                raise ValueError(f'{name}: invalid scriptable policy')
        if p.get('layers', {}).keys() - set(p.get('services', [])):
            raise ValueError(f'{name}: layer for undeclared service')
        catalog.append({**entry, **p})
    unique('port provider', (port for p in catalog for port in p.get('ports', [])))
    return catalog


def validate_policy(name, hook):
    policy = hook.policy
    # Validate the declared policy even in builds without any subscribers.
    result = hook.signature.partition(' -> ')[2].split(' needs ')[0].split(' fails ')[0]
    if policy == 'single':
        if not result or not hook.fallback:
            raise ValueError(f'{name}: single requires a result and fallback')
    elif hook.fallback:
        raise ValueError(f'{name}: only single accepts a fallback')
    elif policy in ('broadcast', 'collect'):
        if result or (policy == 'collect' and 'mut ' not in hook.args):
            raise ValueError(f'{name}: invalid {policy} signature')
    elif policy == 'any_true':
        if result != 'bool':
            raise ValueError(f'{name}: any_true requires bool')
    elif policy == 'first_some':
        if not result.startswith('Option<'):
            raise ValueError(f'{name}: first_some requires Option')
    else:
        raise ValueError(f'{name}: unknown dispatch policy {policy}')


def emit_hook(name, hook, catalog):
    validate_policy(name, hook)
    policy = hook.policy
    subscribers = [(p['id'], p['hooks'][name]) for p in catalog if name in p.get('hooks', {})]
    if policy == 'single' and len(subscribers) > 1:
        raise ValueError(f'duplicate provider for hook: {name}')
    visibility = 'pub' if hook.public else 'priv'
    lines = [f'{visibility} fn plugin_{name}{hook.signature} {{']
    for owner, fn in subscribers:
        guard = f'{hook.plan}.has(.{owner})' if hook.plan else ''
        call = f'{fn}({hook.args})' + ('?' if ' fails ' in hook.signature else '')
        if policy in ('any_true', 'first_some'):
            condition = f'{guard} && {call}' if guard else call
            if policy == 'any_true':
                lines.append(f'    if {condition} {{ return true }}')
            else:
                lines.append(f'    if {condition} is .Some(value) {{ return .Some(move value) }}')
        elif guard:
            body = 'return ' + call if policy == 'single' else call
            lines.append(f'    if {guard} {{ {body} }}')
        else:
            lines.append('    ' + call)
    if policy == 'any_true':
        lines.append('    false')
    elif policy == 'first_some':
        lines.append('    .None')
    elif policy == 'single' and (hook.plan or not subscribers):
        lines.append('    ' + hook.fallback)
    return '\n'.join(lines + ['}'])


def emit_meters(catalog):
    meters = [(p['id'], name, ty) for p in catalog for name, ty in p.get('meters', {}).items()]
    unique('meter slot', (name for _, name, _ in meters))
    fields = ['priv struct PluginMeters {']
    activate = ['priv fn plugin_meter_activate(mut meters: PluginMeters, a: Agent, visible: bool) needs { Runtime } {']
    stop = ['priv fn plugin_meter_stop(mut meters: PluginMeters) needs { kernel.Services } {']
    deadline = ['priv fn plugin_meter_deadline(meters: PluginMeters) -> u64 {', '    let next = std.u64.MAX']
    tick = ['priv fn plugin_meter_tick(mut meters: PluginMeters) -> bool needs { kernel.Services } {', '    let changed = false']
    quotas = ['priv fn plugin_meter_quotas(meters: PluginMeters) -> Vec<plugins.Quota> {',
              '    let items: Vec<plugins.Quota> = []']
    for owner, name, ty in meters:
        fields.append(f'    {name}: {ty} = {ty}.new(),')
        activate.append(f'    if a.config.plugins.has(.{owner}) {{ meters.{name}.activate(a, visible) }} '
                        f'else {{ meters.{name}.stop() }}')
        stop.append(f'    meters.{name}.stop()')
        deadline.append(f'    next = std.num.min(next, meters.{name}.deadline())')
        tick.append(f'    if meters.{name}.tick() {{ changed = true }}')
        quotas.append(f'    items.append_move(meters.{name}.quotas())')
    deadline.append('    next')
    tick.append('    changed')
    quotas.append('    items')
    for lines in (fields, activate, stop, deadline, tick, quotas):
        yield '\n'.join(lines + ['}'])


def compose(catalog):
    commands = [(p['id'], c) for p in catalog for c in p.get('commands', [])]
    tools = [(p['id'], t) for p in catalog for t in p.get('tools', [])]
    services = [s for p in catalog for s in p.get('services', [])]
    layers = [p.get('layers', {}).get(s, s + '.Local') for p in catalog for s in p.get('services', [])]
    workers = [pair for p in catalog for pair in p.get('workers', {}).items()]
    slots = [pair for p in catalog for pair in p.get('state', {}).items()]
    for key in ('id', 'bit', 'name'):
        unique(key, (p[key] for p in catalog))
    for p in catalog:
        if not 0 <= p['bit'] < 32:
            raise ValueError(f"{p['name']}: bit must be in 0..31")
    unique('service', services)
    unique('command key', (c['key'] for _, c in commands))
    unique('tool family', (t['family'] for _, t in tools))
    unique('command', (c['name'] for _, c in commands))
    unique('tool', (name for _, t in tools for name in t.get('names', [])))
    unique('state slot', (name for name, _ in slots))
    unique('worker', (name for name, _ in workers))
    out = ['// Generated by scripts/compose.py from the native plugin catalog and manifests. Do not edit.', 'namespace vampyre.plugins']

    def enum(name, keys, visibility='pub'):
        variants = ', '.join(keys) or 'Unregistered'
        out.append(f'@derive(Copy, Eq)\n{visibility} enum {name} {{ {variants} }}')

    def switch(signature, value, arms, fallback=None, variants=None):
        arms = list(arms)
        # In a small composition every variant may supply an optional binding.
        # Blood rejects a wildcard following an exhaustive enum match.
        if arms and len(arms) == variants:
            fallback = None
        if not arms and fallback is not None:
            out.append(f'{signature} {{ {fallback} }}')
            return
        lines = [f'{signature} {{', f'    match {value} {{']
        lines.extend(f'        {k} => {v},' for k, v in arms)
        if fallback is not None:
            lines.append(f'        _ => {fallback},')
        out.append('\n'.join(lines + ['    }', '}']))

    # Blood requires nonempty enums. An empty command or tool set needs an
    # owner for its placeholder, but that owner has no name, bit or listing.
    ids = [p['id'] for p in catalog]
    placeholder = not commands or not tools
    if 'Unregistered' in ids:
        raise ValueError('reserved plugin id: Unregistered')
    enum('Id', ids + (['Unregistered'] if placeholder else []))
    out.append('pub fn all() -> Vec<Id> { [' + ', '.join('.' + key for key in ids) + '] }')
    switch('pub fn Id.name(id: Id) -> str', 'id', (('.' + p['id'], json.dumps(p['name'])) for p in catalog),
           '""' if placeholder else None)
    switch('priv fn mask(id: Id) -> u32', 'id', (('.' + p['id'], 1 << p['bit']) for p in catalog),
           '0' if placeholder else None)
    enum('Capability', CAPABILITIES)
    switch('priv fn capability_mask(cap: Capability) -> u32', 'cap',
           (('.' + cap, sum(1 << p['bit'] for p in catalog if cap in p.get('capabilities', [])))
            for cap in CAPABILITIES))
    out.append('pub fn Plan.supports(plan: Plan, cap: Capability) -> bool { plan.active & capability_mask(cap) != 0 }')
    out.append('pub fn Plan.disable(mut plan: Plan, cap: Capability) {\n'
               '    plan.active = plan.active ^ (plan.active & capability_mask(cap))\n}')
    default = sum(1 << p['bit'] for p in catalog if p.get('default', True))
    out.append(f'pub fn Plan.base() -> Plan {{ Plan {{ active: {default} }} }}')

    # Trust is resolved before project settings and hence the active plan.
    paths = [literal(file) for p in catalog for file in p.get('project_files', [])]
    out.append(f'pub const PROJECT_FILES: [str; {len(paths)}] = [' + ', '.join(paths) + ']')

    enum('ToolFamily', (t['family'] for _, t in tools))
    switch('pub fn ToolFamily.owner(family: ToolFamily) -> Id', 'family',
           (('.' + t['family'], '.' + owner) for owner, t in tools), '.Unregistered' if not tools else None)
    named = [(' | '.join(map(json.dumps, t['names'])), '.' + t['family']) for _, t in tools if 'names' in t]
    dynamic = [(f"_ if {t['matches']}(name)", '.' + t['family']) for _, t in tools if 'matches' in t]
    switch('pub fn family_named(name: str) -> Option<ToolFamily>', 'name',
           ((key, f'.Some({family})') for key, family in named + dynamic), '.None')
    switch('pub fn Plan.scriptable(plan: Plan, name: str, child: bool) -> bool', 'plan.tool(name)',
           ((f".Some(.{t['family']})", 'false' if t['scriptable'] is False else f"vampyre.{t['scriptable']}(name, child)")
            for _, t in tools if t.get('scriptable', True) is not True), 'true')
    switch('pub fn ToolFamily.inherited_last(family: ToolFamily) -> bool', 'family',
           (('.' + t['family'], 'true') for _, t in tools if t.get('inherit') == 'last'), 'false', len(tools))
    switch('pub fn ToolFamily.renderer(family: ToolFamily) -> Option<vampyre.previews.Renderer>', 'family',
           (('.' + t['family'], f".Some(.{t['renderer']})") for _, t in tools if 'renderer' in t), '.None', len(tools))
    renderers = ' || '.join(f'plan.has(.{owner})' for owner, t in tools if 'renderer' in t)
    out.append(f'pub fn Plan.has_renderers(plan: Plan) -> bool {{ {renderers or "false"} }}')

    # Like enums, Blood bundles cannot be empty.
    if not services:
        out.extend(['pub shareable service Empty {}', 'pub layer Empty.Local: Empty {}'])
        services = ['plugins.Empty']
        layers = ['plugins.Empty.Local']
    out.append('pub bundle Services = { ' + ', '.join('vampyre.' + s for s in services) + ' }')
    out.append('pub bundle Local = { ' + ', '.join('vampyre.' + s for s in layers) + ' }')
    enum('Job', (key if fn.endswith('()') else key + ' { ticket: u64 }' for key, fn in workers))
    switch('pub fn execute(job: Job) needs { vampyre.kernel.Services }', 'job',
           ((f'.{key}', f'vampyre.{fn}') if fn.endswith('()') else (f'.{key}(ticket)', f'vampyre.{fn}(ticket)') for key, fn in workers),
           '' if not workers else None)

    out.append('namespace vampyre')
    state = ['priv struct PluginState {']
    for name, ty in slots:
        default = '.None' if ty.strip().startswith('Option<') else ty + ' {}'
        state.append(f'    {name}: {ty} = {default},')
    out.append('\n'.join(state + ['}']))
    out.extend(emit_meters(catalog))
    out.extend(emit_hook(name, hook, catalog) for name, hook in HOOKS.items())

    enum('NativeCommand', (c['key'] for _, c in commands), 'priv')
    rows = [f'priv const NATIVE_COMMANDS: [CommandSlot; {len(commands)}] = [']
    for _, c in commands:
        rows.append('    .{ name: %s, description: %s, handler: .%s },' %
                    (literal(c['name']), c.get('description_const') or literal(c['description']), c['key']))
    out.append('\n'.join(rows + [']']))
    switch('priv fn command_owner(command: NativeCommand) -> plugins.Id', 'command',
           (('.' + c['key'], '.' + owner) for owner, c in commands), '.Unregistered' if not commands else None)
    switch('priv fn command_source(command: NativeCommand) -> str', 'command_owner(command)',
           (('.' + p['id'], literal('builtin:' + p['source'])) for p in catalog if 'source' in p),
           '"builtin:${command_owner(command).name()}"', len(ids) + int(placeholder))
    for signature, field, expr, fallback in [
        ('command_available(command: NativeCommand, a: Agent) -> bool', 'enabled', '{}(a)', 'true' if commands else 'false'),
        ('command_timing(command: NativeCommand) -> CommandTiming', 'during', '.{}', '.Idle'),
        ('command_options(command: NativeCommand) -> Vec<plugins.Usage>', 'options', '{}()', '[]'),
        ('command_preferences(a: Agent, command: NativeCommand, values: bool) -> Vec<tui.Choice> needs { std.sys.Fs, std.sys.Stdio }',
         'preferences', '{}(a, values)', '[]'),
        ('command_edit_preference(mut a: Agent, command: NativeCommand, key: str) needs { App } fails { Problem }',
         'edit_preference', '{}(mut a, key)?', 'fail problem("This setting is no longer available.")'),
        ('plugin_view(mut a: Agent, command: NativeCommand, args: str) -> bool needs { Display, Runtime } fails { Problem }',
         'view', '{}(mut a, args)?', 'false'),
        ('command_menu(mut a: Agent, command: NativeCommand, args: str) needs { App } fails { Problem }',
         'menu', '{}(mut a, args)?', 'invoke_command(mut a, command, args)?'),
        ('invoke_command(mut a: Agent, command: NativeCommand, args: str) needs { Runtime, Interaction } fails { Problem }',
         'run', '{}(mut a, args)?', None if commands else 'fail problem("No native commands registered.")'),
    ]:
        switch('priv fn ' + signature, 'command',
               (('.' + c['key'], expr.format(c[field])) for _, c in commands if field in c), fallback, len(commands))
    switch('priv fn plugin_available(family: plugins.ToolFamily, a: Agent, name: str) -> bool', 'family',
           (('.' + t['family'], t['enabled'] + '(a, name)') for _, t in tools if 'enabled' in t),
           'true' if tools else 'false', len(tools))
    unavailable = None if tools else 'fail problem("No native tools registered.")'
    switch('priv fn plugin_arguments(family: plugins.ToolFamily, tool: ai.Tool, args: std.json.Value) -> std.json.Value fails { Problem }',
           'family', (('.' + t['family'], t.get('prepare', 'schema.tool_arguments') + '(tool, args)?') for _, t in tools),
           unavailable)
    switch('priv fn call_plugin(family: plugins.ToolFamily, mut a: Agent, id: str, name: str, input: std.json.Value) '
           '-> tools.Outcome needs { Runtime, Interaction } fails { Problem }', 'family',
           (('.' + t['family'], t['call'] + '(mut a, id, name, input)' + ('' if t.get('infallible') else '?')) for _, t in tools),
           unavailable)

    provided = {port for p in catalog for port in p.get('ports', [])}
    out.extend(source.rstrip() for name, source in getattr(catalog, 'ports', {}).items() if name not in provided)
    return '\n\n'.join(out) + '\n'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    bindings = PLUGINS / 'bindings.blood'
    try:
        generated = compose(load_catalog())
    except (KeyError, ValueError, OSError, TypeError) as err:
        raise SystemExit(f'Invalid native plugin catalog: {err}') from err
    if args.check:
        if not bindings.exists() or bindings.read_text() != generated:
            raise SystemExit('Stale native bindings. Run python3 scripts/compose.py')
    else:
        bindings.write_text(generated)
