import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[2] / 'lucidcc/remote_display.py'
SPEC = importlib.util.spec_from_file_location('remote_display', SOURCE)
display = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(display)


def monitor(name, workspace=1):
    return {'name': name, 'width': 2560, 'height': 1440, 'refreshRate': 60,
            'scale': 1.25, 'x': 0, 'y': 0, 'transform': 0, 'vrr': False,
            'disabled': False, 'dpmsStatus': True, 'focused': True,
            'activeWorkspace': {'id': workspace}}


class RemoteDisplayTest(unittest.TestCase):
    def saved(self):
        return {'monitors': [monitor('DP-4')], 'workspaces': [{'id': 1, 'name': '1', 'monitor': 'DP-4'}],
                'options': {'animations:enabled': 1, 'decoration:blur:enabled': 1,
                            'decoration:shadow:enabled': 0}, 'active_window': '0xabc'}

    def test_snapshot_excludes_server_output_and_its_temporary_workspace(self):
        def read(command):
            if command == 'monitors all':
                return [monitor('DP-4'), monitor('hypr-rdp-1', 21)]
            if command == 'workspaces':
                return [{'id': 1, 'monitor': 'DP-4'}, {'id': None, 'name': 'special:comms', 'monitor': 'DP-4'}, {'id': 21, 'monitor': 'hypr-rdp-1'}]
            if command == 'activewindow':
                return {'address': '0xabc'}
            return {'bool': True}
        with patch.object(display, 'query', side_effect=read):
            saved = display.snapshot()
            self.assertEqual([item['name'] for item in saved['monitors']], ['DP-4'])
            self.assertEqual([item['id'] for item in saved['workspaces']], [1])

    def test_intent_is_persisted_before_first_change(self):
        def read(command):
            if command == 'monitors all':
                return [monitor('DP-4'), monitor('hypr-rdp-2', 21)]
            return []
        saved = self.saved()
        events = []
        def persist(state):
            self.assertTrue(state['outputs_changed'])
            self.assertEqual(state['remote_workspace'], 21)
            events.append('persist')
        with patch.object(display, 'query', side_effect=read), patch.object(display, 'evaluate', side_effect=lambda source: events.append('change')):
            display.activate(saved, persist=persist)
        self.assertEqual(events[0], 'persist')

    def test_activation_waits_for_new_headless_and_never_disables_only_output(self):
        with patch.object(display, 'query', return_value=[monitor('DP-4')]), patch.object(display, 'evaluate') as run:
            self.assertIsNone(display.remote_output(self.saved()))
            with self.assertRaises(RuntimeError):
                display.activate(self.saved(), True, True, True)
            run.assert_not_called()

    def test_original_headless_is_not_mistaken_for_authenticated_output(self):
        saved = self.saved()
        saved['monitors'].append(monitor('hypr-rdp-1'))
        with patch.object(display, 'query', return_value=saved['monitors']):
            self.assertIsNone(display.remote_output(saved))

    def test_activation_moves_workspaces_before_disabling_outputs(self):
        def read(command):
            if command == 'monitors all':
                return [monitor('DP-4'), monitor('hypr-rdp-2', 21)]
            return [{'id': 1, 'name': '1', 'monitor': 'DP-4'}]
        with patch.object(display, 'query', side_effect=read), patch.object(display, 'evaluate') as run:
            saved = self.saved()
            display.activate(saved, True, True, True)
            commands = ' '.join(call.args[0] for call in run.call_args_list)
            self.assertLess(commands.index('workspace.move'), commands.index('disabled=true'))
            self.assertIn('hypr-rdp-2', commands)
            self.assertEqual(saved['remote_workspace'], 21)

    def test_mirror_restore_changes_only_saved_effects(self):
        saved = self.saved()
        saved.update(workspaces_changed=False, effects_changed=True)
        with patch.object(display, 'query') as read, patch.object(display, 'evaluate') as run:
            display.restore(saved)
            read.assert_not_called()
            self.assertEqual(run.call_count, 1)
            self.assertIn('hl.config', run.call_args.args[0])

    def test_special_workspace_with_null_id_does_not_break_activation(self):
        def read(command):
            if command == 'monitors all':
                return [monitor('DP-4'), monitor('hypr-rdp-2', 21)]
            return [{'id': None, 'name': 'special:comms', 'monitor': 'DP-4'}]
        with patch.object(display, 'query', side_effect=read), patch.object(display, 'evaluate') as run:
            display.activate(self.saved(), False, True, False)
            self.assertNotIn('workspace.move', ' '.join(call.args[0] for call in run.call_args_list))

    def test_restore_enables_before_moving_and_recovers_new_remote_windows(self):
        saved = self.saved()
        saved.update(remote_output='hypr-rdp-2', remote_workspace=21, effects_changed=True, outputs_changed=True)
        def read(command):
            if command == 'monitors all':
                return [monitor('DP-4'), monitor('hypr-rdp-2', 21)]
            if command == 'workspaces':
                return [{'id': 1, 'name': '1', 'monitor': 'hypr-rdp-2'},
                        {'id': 21, 'name': '21', 'monitor': 'hypr-rdp-2', 'windows': 1}]
            return [{'address': '0xdef', 'workspace': {'id': 21}}]
        with patch.object(display, 'query', side_effect=read), patch.object(display, 'evaluate') as run:
            display.restore(saved)
            commands = ' '.join(call.args[0] for call in run.call_args_list)
            self.assertLess(commands.index('disabled=false'), commands.index('workspace.move'))
            self.assertIn('window.move', commands)
            self.assertIn('address:0xdef', commands)
            self.assertIn('decoration.shadow.enabled', commands)
            self.assertNotIn('hl.reload', commands)


if __name__ == '__main__':
    unittest.main()
