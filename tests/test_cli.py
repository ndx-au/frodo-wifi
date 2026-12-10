import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

APP = Path(__file__).resolve().parents[1] / 'app'


def script(name):
    with patch.dict(sys.modules), patch.object(sys, 'path', sys.path[:]):
        return runpy.run_path(str(APP / name))


class CliTests(unittest.TestCase):
    def test_status_without_preference(self):
        status = script('frodo-wifi')['status']
        with patch.dict(status.__globals__, config=dict(interface='lo', preferred_ssid='', grace_seconds=7),
                        wpa=Mock(return_value=''), command=Mock(return_value='[]'),
                        subprocess=Mock()):
            output = status()
        self.assertIn('7s grace', output)
        self.assertNotIn('preferred', output)

    def test_status_systemctl_timeout_and_oserror(self):
        status = script('frodo-wifi')['status']
        for exc in (subprocess.TimeoutExpired(['systemctl'], 10), OSError('systemctl missing')):
            with self.subTest(exc=type(exc).__name__):
                run = Mock(side_effect=exc)
                with patch.dict(status.__globals__, config=dict(interface='lo', preferred_ssid='', grace_seconds=7),
                                wpa=Mock(return_value=''), command=Mock(return_value='[]')), \
                     patch.object(status.__globals__['subprocess'], 'run', run):
                    output = status()
                run.assert_called_once_with(['systemctl', 'is-active', '--quiet', 'frodo-wifi-recovery.timer'], timeout=10)
                self.assertIn('Recovery    inactive', output)

    def test_save_and_permission_failure(self):
        save = script('frodo-wifi-add')['save']
        for saved in (True, False):
            calls = []

            def request(command, calls=calls, saved=saved):
                calls.append(command)
                return {b'LIST_NETWORKS': b'network id / ssid / bssid / flags',
                        b'ADD_NETWORK': b'3', b'SAVE_CONFIG': b'OK' if saved else b'FAIL'}.get(command, b'OK')

            if saved:
                save(request, b'Cafe', b'password', True)
                self.assertEqual(calls[-1], b'SAVE_CONFIG')
            else:
                with self.assertRaisesRegex(RuntimeError, 'update_config=1'):
                    save(request, b'Cafe', b'password', True)
                self.assertEqual(calls[-1], b'REMOVE_NETWORK 3')
            self.assertIn(b'SET_NETWORK 3 ssid 43616665', calls)
            self.assertNotIn(b'password', b' '.join(calls))

    def test_update_existing_profile(self):
        save = script('frodo-wifi-add')['save']
        calls = []

        def request(command):
            calls.append(command)
            return {b'LIST_NETWORKS': b'network id / ssid / bssid / flags\n8\tCafe\tany\t',
                    b'GET_NETWORK 8 ssid': b'"Cafe"'}.get(command, b'OK')

        save(request, b'Cafe', b'updated password', False)
        self.assertNotIn(b'ADD_NETWORK', calls)
        self.assertIn(b'SET_NETWORK 8 scan_ssid 0', calls)
        self.assertEqual(calls[-1], b'SAVE_CONFIG')

    def test_checkout_cannot_auto_sudo(self):
        main = script('frodo-wifi')['main']
        with patch.object(sys, 'argv', ['frodo-wifi', 'status']), patch.object(os, 'geteuid', return_value=1000), patch.object(os, 'execv') as execute:
            with self.assertRaisesRegex(RuntimeError, 'requires the installed'):
                main()
            execute.assert_not_called()

    def test_menu_logs_without_interface(self):
        main = script('frodo-wifi')['main']
        dialog = Mock(side_effect=['1', '', '5', '', '6'])
        with patch.dict(main.__globals__, dialog=dialog, load=lambda: {'interface': None},
                        logs=lambda: 'Journal entry', syslog=Mock()), patch.object(os, 'geteuid', return_value=0), patch.object(sys, 'argv', ['frodo-wifi']), patch.object(sys.stdin, 'isatty', return_value=True), patch.object(sys.stdout, 'isatty', return_value=True):
            main()
        self.assertIn('No wireless interface', dialog.call_args_list[1].args[-1])
        self.assertEqual(dialog.call_args_list[3].args[-1], 'Journal entry')

    def test_logs_empty_match_success_and_failures(self):
        logs = script('frodo-wifi')['logs']
        with patch.object(logs.__globals__['subprocess'], 'run',
                          return_value=subprocess.CompletedProcess(['journalctl'], 1, stdout='', stderr='')):
            self.assertEqual(logs(), 'No recent Wi-Fi events for this boot.')

        with patch.object(logs.__globals__['subprocess'], 'run',
                          return_value=subprocess.CompletedProcess(['journalctl'], 0, stdout='  2026-12-10 Wi-Fi ready \n', stderr='')):
            self.assertEqual(logs(), '2026-12-10 Wi-Fi ready')

        for returncode, stderr, pattern in (
            (2, 'Failed to open system journal', 'Failed to open system journal'),
            (1, 'journalctl: invalid option', 'journalctl: invalid option'),
            (2, '', 'journalctl failed'),
        ):
            with self.subTest(returncode=returncode, stderr=stderr):
                with patch.object(logs.__globals__['subprocess'], 'run',
                                  return_value=subprocess.CompletedProcess(['journalctl'], returncode, stdout='', stderr=stderr)):
                    with self.assertRaisesRegex(RuntimeError, pattern):
                        logs()

    def test_status_scan_and_profiles_decode_escaped_ssids(self):
        ns = script('frodo-wifi')
        status = ns['status']
        scan = ns['scan']
        profiles = ns['profiles']
        wpa_outputs = {
            ('status',): 'wpa_state=COMPLETED\nssid=Caf\\xc3\\xa9 Wi-Fi\nbssid=aa:bb:cc:dd:ee:ff\nfreq=2412',
            ('signal_poll',): 'RSSI=-52',
            ('scan',): 'OK',
            ('scan_results',): 'bssid / frequency / signal level / flags / ssid\naa:bb:cc:dd:ee:ff\t2412\t-52\t[WPA2-PSK-CCMP]\tCaf\\xc3\\xa9 Wi-Fi\n11:22:33:44:55:66\t2437\t-60\t[WPA2-PSK-CCMP]\tMy \\"Wi\\\\Fi\\"',
            ('list_networks',): 'network id / ssid / bssid / flags\n0\tCaf\\xc3\\xa9 Wi-Fi\tany\t[CURRENT]\n1\tMy \\"Wi\\\\Fi\\"\tany\t',
        }
        with patch.dict(status.__globals__, config=dict(interface='lo', preferred_ssid='Café Wi-Fi', grace_seconds=7),
                        wpa=lambda *args: wpa_outputs[args],
                        command=Mock(return_value='[]'),
                        require_interface=Mock(),
                        subprocess=Mock()), \
             patch.object(status.__globals__['time'], 'sleep'):
            status_out = status()
            scan_out = scan()
            profiles_out = profiles()

        self.assertIn('Network     Café Wi-Fi', status_out)
        self.assertIn('Café Wi-Fi', scan_out)
        self.assertIn('My "Wi\\Fi"', scan_out)
        self.assertNotIn('\\xc3\\xa9', status_out + scan_out)
        self.assertEqual(profiles_out, {'0': 'Café Wi-Fi', '1': 'My "Wi\\Fi"'})

    def test_isolated_shebang_via_symlink(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            lib = root / 'lib'
            lib.mkdir()
            (lib / 'settings.py').write_text(
                'import sys\nassert sys.flags.isolated\ndef load(): return {"interface": None}\n')
            (root / 'settings.py').write_text('raise AssertionError("untrusted settings")\n')
            for name in ('frodo-wifi', 'frodo-wifi-add'):
                shutil.copy2(APP / name, lib / name)
                entry = root / name
                entry.symlink_to(lib / name)
                args = [entry, 'status'] if name == 'frodo-wifi' else [entry]
                result = subprocess.run(args, cwd=root, env=dict(os.environ, PYTHONPATH=temp),
                                        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 1)
                expected = ('No wireless interface' if os.geteuid() == 0 else
                            'Automatic sudo requires' if name == 'frodo-wifi' else 'Run with sudo')
                self.assertTrue(result.stderr.startswith(expected), result.stderr)
