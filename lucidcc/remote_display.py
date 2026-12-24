"""Temporary Hyprland display changes for an authenticated RDP session.

The caller owns the durable snapshot and serializes activate/restore calls.
No preferences or monitor configuration files are written here.
"""

import json
import subprocess
import time


EFFECTS = ('animations:enabled', 'decoration:blur:enabled', 'decoration:shadow:enabled')


def normal_workspace(workspace):
    return isinstance(workspace.get('id'), int) and workspace['id'] > 0


def hyprctl(*arguments):
    try:
        result = subprocess.run(['hyprctl', *arguments], capture_output=True, text=True,
                                timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(f'Hyprland control failed: {error}') from error
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or 'Hyprland control failed')
    return result.stdout


def query(command):
    try:
        return json.loads(hyprctl('-j', *command.split()))
    except (ValueError, TypeError) as error:
        raise RuntimeError(f'Invalid Hyprland response for {command}') from error


def evaluate(source):
    result = hyprctl('eval', source).strip()
    if result and result.lower() != 'ok':
        raise RuntimeError(f'Hyprland rejected remote display change: {result}')


def quote(value):
    return json.dumps(str(value), ensure_ascii=False)


def workspace_selector(workspace):
    return str(int(workspace['id']))


def snapshot():
    monitors = [monitor for monitor in query('monitors all')
                if not monitor['name'].startswith('hypr-rdp')]
    if not any(not item.get('disabled', False) for item in monitors):
        raise RuntimeError('No active local display is available to restore')
    options = {}
    for name in EFFECTS:
        option = query('getoption ' + name)
        value = option.get('bool', option.get('int'))
        if value not in (0, 1):
            raise RuntimeError(f'Cannot save Hyprland option {name}')
        options[name] = value
    physical_names = {monitor['name'] for monitor in monitors}
    workspaces = [workspace for workspace in query('workspaces')
                  if normal_workspace(workspace) and workspace.get('monitor') in physical_names]
    return {'monitors': monitors, 'workspaces': workspaces,
            'options': options, 'active_window': query('activewindow').get('address', '')}


def remote_output(saved):
    original = {monitor['name'] for monitor in saved['monitors']}
    candidates = [monitor['name'] for monitor in query('monitors all')
                  if monitor['name'] not in original and not monitor.get('disabled', False)
                  and monitor['name'].startswith('hypr-rdp')]
    if len(candidates) > 1:
        raise RuntimeError('Multiple new virtual displays appeared; office displays remain enabled')
    return candidates[0] if candidates else None


def local_display_active():
    return any(not m['name'].startswith('hypr-rdp') and not m.get('disabled', False)
               for m in query('monitors all'))


def activate(saved, reduce_motion=True, virtual=True, disable_monitors=True, persist=None):
    target = remote_output(saved) if virtual else None
    if virtual and not target:
        raise RuntimeError('The authenticated RDP virtual display is not ready')
    if disable_monitors and not target:
        raise RuntimeError('A remote virtual display is required before disabling office displays')
    monitors = query('monitors all')
    saved['effects_changed'] = reduce_motion
    saved['outputs_changed'] = disable_monitors
    saved['workspaces_changed'] = bool(target)
    if target:
        saved['remote_output'] = target
        remote = next(monitor for monitor in monitors if monitor['name'] == target)
        saved['remote_workspace'] = remote.get('activeWorkspace', {}).get('id')
    if persist:
        persist(saved)
    if target:
        for workspace in query('workspaces'):
            if not normal_workspace(workspace) or workspace.get('monitor') == target:
                continue
            evaluate('hl.dispatch(hl.dsp.workspace.move({workspace=' + workspace_selector(workspace)
                     + ',monitor=' + quote(target) + '}))')
        focused = next((monitor for monitor in saved['monitors'] if monitor.get('focused')), None)
        if focused and focused.get('activeWorkspace', {}).get('id', 0) > 0:
            evaluate('hl.dispatch(hl.dsp.focus({monitor=' + quote(target) + '})); '
                     'hl.dispatch(hl.dsp.focus({workspace='
                     + str(focused['activeWorkspace']['id']) + '}))')
    if reduce_motion:
        evaluate('hl.config({["animations.enabled"]=false,["decoration.blur.enabled"]=false,'
                 '["decoration.shadow.enabled"]=false})')
    if disable_monitors:
        for monitor in saved['monitors']:
            if not monitor.get('disabled', False) and monitor['name'] != target:
                evaluate('local remote=hl.get_monitor(' + quote(target) + '); '
                         'assert(remote and remote.enabled, "Remote display disconnected"); '
                         'hl.monitor({output=' + quote(monitor['name']) + ',disabled=true})')


def monitor_spec(monitor):
    if monitor.get('disabled', False):
        return '{output=' + quote(monitor['name']) + ',disabled=true}'
    width, height = monitor['width'], monitor['height']
    if monitor.get('transform', 0) % 2:
        width, height = height, width
    mode = f'{width}x{height}@{monitor.get("refreshRate", 60):.5f}'
    fields = ['output=' + quote(monitor['name']), 'disabled=false', 'mode=' + quote(mode),
              'position=' + quote(f'{monitor.get("x", 0)}x{monitor.get("y", 0)}'),
              'scale=' + str(float(monitor.get('scale', 1))),
              'transform=' + str(int(monitor.get('transform', 0))),
              'vrr=' + ('1' if monitor.get('vrr', False) else '0'),
              'mirror=' + quote('' if monitor.get('mirrorOf', 'none') == 'none' else monitor['mirrorOf'])]
    return '{' + ','.join(fields) + '}'


def restore(saved):
    errors = []

    def attempt(source):
        try:
            evaluate(source)
        except RuntimeError as error:
            errors.append(str(error))

    def restore_effects():
        if saved.get('effects_changed'):
            fields = [f'[{quote(name.replace(":", "."))}]=' + ('true' if saved['options'][name] else 'false')
                      for name in EFFECTS]
            attempt('hl.config({' + ','.join(fields) + '})')

    if not saved.get('workspaces_changed', bool(saved.get('remote_output'))):
        restore_effects()
        if errors:
            raise RuntimeError('; '.join(errors))
        return

    # Enabling physical outputs comes first, including when the server already
    # removed its virtual display. Keep trying other restores after one failure.
    if saved.get('outputs_changed'):
        for monitor in saved['monitors']:
            attempt('hl.monitor(' + monitor_spec(monitor) + ')')
    expected = [m for m in saved['monitors'] if not m.get('disabled', False)]
    # Output reconfiguration completes asynchronously, especially after DPMS.
    for retry in range(20):
        current = {monitor['name'] for monitor in query('monitors all')
                   if not monitor.get('disabled', False)}
        available = [m for m in expected if m['name'] in current]
        if len(available) == len(expected):
            break
        if retry == 10 and not available:
            for monitor in expected:
                attempt('hl.monitor({output=' + quote(monitor['name'])
                        + ',disabled=false,mode="preferred",position="auto",scale="1"})')
        time.sleep(0.1)
    if not available:
        raise RuntimeError('Office displays could not be restored; keep the remote display active')
    primary = next((monitor for monitor in available if monitor.get('focused')), available[0])
    existing = {workspace['id']: workspace for workspace in query('workspaces') if normal_workspace(workspace)}
    original = {workspace['id'] for workspace in saved['workspaces'] if normal_workspace(workspace)}
    for workspace in saved['workspaces']:
        if not normal_workspace(workspace):
            continue
        if workspace['id'] in existing:
            destination = workspace['monitor'] if workspace['monitor'] in current else primary['name']
            attempt('hl.dispatch(hl.dsp.workspace.move({workspace=' + workspace_selector(workspace)
                    + ',monitor=' + quote(destination) + '}))')
    fallback = primary.get('activeWorkspace', {}).get('id', 1)
    if not isinstance(fallback, int) or fallback < 1:
        fallback = 1
    remote_workspace = saved.get('remote_workspace')
    transient = {identifier for identifier, workspace in existing.items()
                 if identifier not in original and identifier > 0
                 and (identifier == remote_workspace or
                      (identifier > 20 and workspace.get('monitor') == saved.get('remote_output')))}
    for client in query('clients'):
        if client.get('workspace', {}).get('id') in transient:
            attempt('hl.dispatch(hl.dsp.window.move({window=' + quote('address:' + client['address'])
                    + ',workspace=' + str(fallback) + ',follow=false}))')
    # Other new workspaces remain reachable on a physical output.
    for identifier, workspace in existing.items():
        if identifier not in original and identifier not in transient and workspace.get('monitor') not in {m['name'] for m in available}:
            attempt('hl.dispatch(hl.dsp.workspace.move({workspace=' + workspace_selector(workspace)
                    + ',monitor=' + quote(primary['name']) + '}))')
    restore_effects()
    for monitor in available:
        workspace = monitor.get('activeWorkspace', {}).get('id')
        if workspace and workspace > 0:
            attempt('hl.dispatch(hl.dsp.focus({monitor=' + quote(monitor['name']) + '})); '
                    'hl.dispatch(hl.dsp.focus({workspace=' + str(workspace) + '}))')
    attempt('hl.dispatch(hl.dsp.focus({monitor=' + quote(primary['name']) + '}))')
    if saved.get('active_window'):
        # Closed windows are expected during remote work and need no recovery.
        addresses = {client.get('address') for client in query('clients')}
        if saved['active_window'] in addresses:
            attempt('hl.dispatch(hl.dsp.focus({window=' + quote('address:' + saved['active_window']) + '}))')
    if saved.get('outputs_changed'):
        for monitor in available:
            action = 'enable' if monitor.get('dpmsStatus', True) else 'disable'
            attempt('hl.dispatch(hl.dsp.dpms({monitor=' + quote(monitor['name'])
                    + ',action=' + quote(action) + '}))')
    if errors:
        raise RuntimeError('; '.join(errors))
