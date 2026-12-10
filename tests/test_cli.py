import hashlib
import io
import json
import os
import runpy
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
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
                save(request, b'Cafe', b'secret-pass', True)
                self.assertEqual(calls[-1], b'SAVE_CONFIG')
            else:
                with self.assertRaisesRegex(RuntimeError, 'update_config=1'):
                    save(request, b'Cafe', b'secret-pass', True)
                self.assertEqual(calls[-1], b'REMOVE_NETWORK 3')
            self.assertIn(b'SET_NETWORK 3 ssid 43616665', calls)
            self.assertNotIn(b'secret-pass', b' '.join(calls))

    def test_update_existing_profile(self):
        save = script('frodo-wifi-add')['save']
        calls = []

        def request(command):
            calls.append(command)
            return {b'LIST_NETWORKS': b'network id / ssid / bssid / flags\n8\tCafe\tany\t',
                    b'GET_NETWORK 8 ssid': b'"Cafe"'}.get(command, b'OK')

        save(request, b'Cafe', b'updated password', False)
        self.assertNotIn(b'ADD_NETWORK', calls)
        self.assertIn(b'SET_NETWORK 8 key_mgmt WPA-PSK SAE', calls)
        self.assertIn(b'SET_NETWORK 8 sae_password ' + b'updated password'.hex().encode(), calls)
        self.assertIn(b'SET_NETWORK 8 scan_ssid 0', calls)
        self.assertNotIn(b'updated password', b' '.join(calls))
        self.assertEqual(calls[-1], b'SAVE_CONFIG')

    def test_save_wpa3_transition_and_wpa2_fallback(self):
        save = script('frodo-wifi-add')['save']
        password = b'correct-horse-battery'
        expected_key = hashlib.pbkdf2_hmac('sha1', password, b'Cafe', 4096, 32).hex().encode()
        expected_sae = password.hex().encode()

        # 1. Full WPA2/WPA3 transition support (SAE + 802.11w optional PMF + PBKDF2 PSK)
        calls = []

        def request_sae(command):
            calls.append(command)
            return {b'LIST_NETWORKS': b'network id / ssid / bssid / flags',
                    b'ADD_NETWORK': b'4'}.get(command, b'OK')

        save(request_sae, b'Cafe', password, False)
        self.assertIn(b'SET_NETWORK 4 key_mgmt WPA-PSK SAE', calls)
        self.assertIn(b'SET_NETWORK 4 sae_password ' + expected_sae, calls)
        self.assertIn(b'SET_NETWORK 4 ieee80211w 1', calls)
        self.assertIn(b'SET_NETWORK 4 psk ' + expected_key, calls)
        self.assertNotIn(password, b' '.join(calls))

        # 2. Fallback to WPA2-PSK when supplicant rejects SAE key_mgmt
        calls = []

        def request_no_sae(command):
            calls.append(command)
            if command == b'SET_NETWORK 4 key_mgmt WPA-PSK SAE':
                return b'FAIL'
            return {b'LIST_NETWORKS': b'network id / ssid / bssid / flags',
                    b'ADD_NETWORK': b'4'}.get(command, b'OK')

        save(request_no_sae, b'Cafe', password, False)
        self.assertIn(b'SET_NETWORK 4 key_mgmt WPA-PSK', calls)
        self.assertIn(b'SET_NETWORK 4 psk ' + expected_key, calls)
        self.assertFalse(any(b'sae_password' in c or b'ieee80211w' in c for c in calls))

        # 3. Fallback to WPA2-PSK when supplicant rejects sae_password
        calls = []

        def request_no_sae_pw(command):
            calls.append(command)
            if command.startswith(b'SET_NETWORK 4 sae_password '):
                return b'FAIL'
            return {b'LIST_NETWORKS': b'network id / ssid / bssid / flags',
                    b'ADD_NETWORK': b'4'}.get(command, b'OK')

        save(request_no_sae_pw, b'Cafe', password, False)
        self.assertIn(b'SET_NETWORK 4 key_mgmt WPA-PSK', calls)
        self.assertEqual(calls[-1], b'SAVE_CONFIG')

        # 4. IEEE 802.11w rejection does not abort WPA3/WPA2 setup
        calls = []

        def request_no_pmf(command):
            calls.append(command)
            if command == b'SET_NETWORK 4 ieee80211w 1':
                return b'FAIL'
            return {b'LIST_NETWORKS': b'network id / ssid / bssid / flags',
                    b'ADD_NETWORK': b'4'}.get(command, b'OK')

        save(request_no_pmf, b'Cafe', password, False)
        self.assertEqual(calls[-1], b'SAVE_CONFIG')

    def test_save_rollback_preserves_original_error(self):
        save = script('frodo-wifi-add')['save']
        for rollback_response in (b'FAIL', OSError('socket gone')):
            with self.subTest(rollback=rollback_response):
                calls = []

                def request(command, calls=calls, rollback_response=rollback_response):
                    calls.append(command)
                    if command == b'SAVE_CONFIG':
                        return b'FAIL'
                    if command == b'REMOVE_NETWORK 5':
                        if isinstance(rollback_response, Exception):
                            raise rollback_response
                        return rollback_response
                    return {b'LIST_NETWORKS': b'network id / ssid / bssid / flags',
                            b'ADD_NETWORK': b'5'}.get(command, b'OK')

                with self.assertRaises(RuntimeError) as ctx:
                    save(request, b'Cafe', b'password', False)
                self.assertIn('update_config=1', str(ctx.exception))
                self.assertIn('Cleanup failed:', str(ctx.exception))
                self.assertIn('update_config=1', str(ctx.exception.__cause__))
                self.assertEqual(calls[-1], b'REMOVE_NETWORK 5')

        # Existing profile update: preserve SAVE_CONFIG error if RECONFIGURE raises OSError
        calls = []

        def request_update(command):
            calls.append(command)
            if command == b'SAVE_CONFIG':
                return b'FAIL'
            if command == b'RECONFIGURE':
                raise OSError('reload socket broken')
            return {b'LIST_NETWORKS': b'network id / ssid / bssid / flags\n8\tCafe\tany\t',
                    b'GET_NETWORK 8 ssid': b'"Cafe"'}.get(command, b'OK')

        with self.assertRaises(RuntimeError) as ctx:
            save(request_update, b'Cafe', b'password', False)
        self.assertIn('update_config=1', str(ctx.exception))
        self.assertIn('Reload failed', str(ctx.exception))
        self.assertEqual(calls[-1], b'RECONFIGURE')

    def test_known_bad_passphrase_and_declined_set_network(self):
        save = script('frodo-wifi-add')['save']
        for bad_pw in (b'1234567', b'a' * 64, b'bad\x00pass', b'bad\npass', b'bad\rpass'):
            with self.subTest(bad_pw_len=len(bad_pw)):
                calls = []
                with self.assertRaisesRegex(ValueError, '8–63 bytes'):
                    save(lambda cmd, calls=calls: calls.append(cmd) or b'OK', b'Cafe', bad_pw, False)
                self.assertEqual(calls, [])

        for declined in (b'SET_NETWORK 6 scan_ssid 0', b'SET_NETWORK 6 key_mgmt WPA-PSK', b'SET_NETWORK 6 psk '):
            with self.subTest(declined=declined):
                calls = []

                def request(command, calls=calls, declined=declined):
                    calls.append(command)
                    if command == b'SET_NETWORK 6 key_mgmt WPA-PSK SAE' and declined == b'SET_NETWORK 6 key_mgmt WPA-PSK':
                        return b'FAIL'
                    if command.startswith(declined):
                        return b'FAIL'
                    return {b'LIST_NETWORKS': b'network id / ssid / bssid / flags',
                            b'ADD_NETWORK': b'6'}.get(command, b'OK')

                with self.assertRaisesRegex(RuntimeError, 'Controller declined SET_NETWORK'):
                    save(request, b'Cafe', b'password', False)
                self.assertEqual(calls[-1], b'REMOVE_NETWORK 6')

    def test_control_socket_session_and_msg_trunc(self):
        settings = script('settings.py')
        ControlSocket = settings['ControlSocket']
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ctrl_dir = root / 'wpa'
            run_dir = root / 'run'
            ctrl_dir.mkdir()
            run_dir.mkdir()
            received = []
            server = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            server.bind(str(ctrl_dir / 'wifi0'))
            server.settimeout(0.2)
            stop = threading.Event()

            def serve():
                while not stop.is_set():
                    try:
                        data, addr = server.recvfrom(4096)
                    except TimeoutError:
                        continue
                    received.append((addr, data))
                    server.sendto(b'OK\n', addr)

            thread = threading.Thread(target=serve, daemon=True)
            thread.start()
            try:
                with ControlSocket('wifi0', run_dir, ctrl_dir=ctrl_dir, timeout=1) as ctrl:
                    self.assertEqual(ctrl.request(b'PING'), b'OK')
                    self.assertEqual(ctrl.request(b'SAVE_CONFIG'), b'OK')
                self.assertEqual(len(received), 2)
                self.assertEqual(received[0][0], received[1][0])
                self.assertEqual(list(run_dir.iterdir()), [])
            finally:
                stop.set()
                thread.join(timeout=2)
                server.close()

        # Verify MSG_TRUNC raises RuntimeError and cleans up runtime_dir
        with tempfile.TemporaryDirectory() as temp:
            run_dir = Path(temp)
            fake_sock = Mock()
            fake_sock.recvmsg.return_value = (b'truncated', [], socket.MSG_TRUNC, None)
            with patch.object(settings['socket'], 'socket', return_value=fake_sock):
                with ControlSocket('wifi0', run_dir, ctrl_dir=run_dir, timeout=1) as ctrl:
                    with self.assertRaisesRegex(RuntimeError, 'Incomplete controller response'):
                        ctrl.request(b'PING')
            fake_sock.close.assert_called_once()
            self.assertEqual(list(run_dir.iterdir()), [])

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

    def test_doctor_all_checks_pass(self):
        ns = script('frodo-wifi')
        main = ns['main']
        with tempfile.TemporaryDirectory() as temp:
            sys_net = Path(temp) / 'net'
            (sys_net / 'wlan0' / 'phy80211').mkdir(parents=True)
            (sys_net / 'wlan0' / 'phy80211' / 'name').write_text('phy0\n')
            rfkill_json = json.dumps({'rfkilldevices': [{'id': 0, 'type': 'wlan', 'device': 'phy0', 'soft': 'unblocked', 'hard': 'unblocked'}]})

            def fake_run(args, **_kwargs):
                if str(args[0]).endswith('check-backend'):
                    return subprocess.CompletedProcess(args, 0, stdout='', stderr='')
                if args == ['rfkill', '-J']:
                    return subprocess.CompletedProcess(args, 0, stdout=rfkill_json, stderr='')
                raise AssertionError(f'Unexpected subprocess.run call: {args}')

            def fake_command(*args, **_kwargs):
                if args == ('ip', '-j', '-4', 'addr', 'show', 'dev', 'wlan0'):
                    return json.dumps([{'addr_info': [{'scope': 'global', 'local': '192.0.2.10'}]}])
                if args == ('ip', '-j', '-4', 'route', 'show', 'default', 'dev', 'wlan0'):
                    return json.dumps([{'gateway': '192.0.2.1', 'flags': []}])
                raise AssertionError(f'Unexpected command call: {args}')

            stdout = io.StringIO()
            with patch.dict(main.__globals__, load=lambda: {'interface': 'wlan0', 'preferred_ssid': '', 'grace_seconds': 30},
                            command=fake_command,
                            wpa=Mock(return_value='1'),
                            syslog=Mock()), \
                 patch.object(main.__globals__['settings'], 'SYS_NET', sys_net), \
                 patch.object(main.__globals__['subprocess'], 'run', side_effect=fake_run), \
                 patch.object(os, 'geteuid', return_value=0), \
                 patch.object(sys, 'argv', ['frodo-wifi', 'doctor']), \
                 redirect_stdout(stdout):
                main()

            out = stdout.getvalue()
            for check_name in ('check-backend', 'rfkill', 'ipv4-route', 'update_config'):
                self.assertIn(f'[PASS] {check_name}:', out)
            self.assertNotIn('[FAIL]', out)

    def test_doctor_individual_failures_and_secret_hygiene(self):
        ns = script('frodo-wifi')
        g = ns['run_doctor'].__globals__
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            sys_net = root / 'net'
            (sys_net / 'wlan0' / 'phy80211').mkdir(parents=True)
            (sys_net / 'wlan0' / 'phy80211' / 'name').write_text('phy0\n')
            wpa_dir = root / 'wpa_conf'
            wpa_dir.mkdir()
            conf_file = wpa_dir / 'wpa_supplicant-wlan0.conf'
            conf_file.write_text('ctrl_interface=/run/wpa_supplicant\nupdate_config=0\nnetwork={\n\tssid="Home"\n\tpsk="super-secret-psk"\n}\n')

            # 1. Soft-blocked rfkill
            rfkill_soft = json.dumps({'rfkilldevices': [{'id': 0, 'type': 'wlan', 'device': 'phy0', 'soft': 'blocked', 'hard': 'unblocked'}]})
            with patch.object(g['settings'], 'SYS_NET', sys_net), \
                 patch.object(g['subprocess'], 'run', return_value=subprocess.CompletedProcess(['rfkill', '-J'], 0, stdout=rfkill_soft, stderr='')):
                res = ns['check_rfkill_diag']('wlan0')
            self.assertFalse(res['ok'])
            self.assertIn('rfkill unblock wifi', res['remediation'])

            # 2. Hard-blocked rfkill via sysfs fallback when rfkill binary is missing
            rfkill_sys = root / 'rfkill_sys'
            (rfkill_sys / 'rfkill0').mkdir(parents=True)
            (rfkill_sys / 'rfkill0' / 'type').write_text('wlan\n')
            (rfkill_sys / 'rfkill0' / 'name').write_text('phy0\n')
            (rfkill_sys / 'rfkill0' / 'soft').write_text('0\n')
            (rfkill_sys / 'rfkill0' / 'hard').write_text('1\n')
            with patch.dict(g, RFKILL_SYS=rfkill_sys), \
                 patch.object(g['settings'], 'SYS_NET', sys_net), \
                 patch.object(g['subprocess'], 'run', side_effect=FileNotFoundError('rfkill')):
                res = ns['check_rfkill_diag']('wlan0')
            self.assertFalse(res['ok'])
            self.assertIn('hard-blocked', res['detail'])

            # 3. IPv4 address present without active default route
            def fake_ip(*args):
                if 'addr' in args:
                    return json.dumps([{'addr_info': [{'scope': 'global', 'local': '192.0.2.10'}]}])
                return json.dumps([{'gateway': '192.0.2.1', 'flags': ['linkdown']}])

            with patch.dict(g, command=fake_ip), patch.object(g['settings'], 'SYS_NET', sys_net):
                res = ns['check_ipv4_route_diag']('wlan0')
            self.assertFalse(res['ok'])
            self.assertIn('default gateway', res['detail'])

            # 4. update_config=0 in conf file fallback without leaking network PSK
            with patch.dict(g, WPA_CONF_DIR=wpa_dir, wpa=Mock(side_effect=RuntimeError('declined'))):
                res = ns['check_update_config_diag']('wlan0')
            self.assertFalse(res['ok'])
            self.assertIn('update_config=0', res['detail'])
            self.assertIn('update_config=1', res['remediation'])
            self.assertNotIn('super-secret-psk', json.dumps(res))

    def test_doctor_known_bad_missing_control_socket(self):
        ns = script('frodo-wifi')
        main = ns['main']
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            sys_net = root / 'net'
            (sys_net / 'wlan0').mkdir(parents=True)
            wpa_dir = root / 'wpa_conf'
            wpa_dir.mkdir()
            (wpa_dir / 'wpa_supplicant.conf').write_text('update_config=1\n')
            rfkill_ok = json.dumps({'rfkilldevices': [{'id': 0, 'type': 'wlan', 'device': 'phy0', 'soft': 'unblocked', 'hard': 'unblocked'}]})

            def fake_run(args, **_kwargs):
                if str(args[0]).endswith('check-backend'):
                    return subprocess.CompletedProcess(
                        args, 1, stdout='', stderr='Check the existing wpa_supplicant control socket for wlan0.\n'
                    )
                if args == ['rfkill', '-J']:
                    return subprocess.CompletedProcess(args, 0, stdout=rfkill_ok, stderr='')
                raise AssertionError(f'Unexpected subprocess.run call: {args}')

            def fake_command(*args, **_kwargs):
                if args == ('ip', '-j', '-4', 'addr', 'show', 'dev', 'wlan0'):
                    return json.dumps([{'addr_info': [{'scope': 'global', 'local': '192.0.2.10'}]}])
                if args == ('ip', '-j', '-4', 'route', 'show', 'default', 'dev', 'wlan0'):
                    return json.dumps([{'gateway': '192.0.2.1', 'flags': []}])
                raise AssertionError(f'Unexpected command call: {args}')

            stdout = io.StringIO()
            with patch.dict(main.__globals__, load=lambda: {'interface': 'wlan0', 'preferred_ssid': '', 'grace_seconds': 30},
                            command=fake_command,
                            wpa=Mock(side_effect=RuntimeError('wpa_cli failed')),
                            WPA_CONF_DIR=wpa_dir,
                            syslog=Mock()), \
                 patch.object(main.__globals__['settings'], 'SYS_NET', sys_net), \
                 patch.object(main.__globals__['subprocess'], 'run', side_effect=fake_run), \
                 patch.object(os, 'geteuid', return_value=0), \
                 patch.object(sys, 'argv', ['frodo-wifi', 'doctor']), \
                 redirect_stdout(stdout):
                with self.assertRaises(SystemExit) as ctx:
                    main()

            self.assertEqual(ctx.exception.code, 1)
            out = stdout.getvalue()
            self.assertIn('[FAIL] check-backend:', out)
            self.assertIn('/run/wpa_supplicant/wlan0', out)
            self.assertIn('[PASS] rfkill:', out)
            self.assertIn('[PASS] ipv4-route:', out)
            self.assertIn('[PASS] update_config:', out)

    def test_sudo_reexec_forwards_doctor(self):
        main = script('frodo-wifi')['main']
        with patch.object(sys, 'argv', ['frodo-wifi', 'doctor']), \
             patch.object(os, 'geteuid', return_value=1000), \
             patch.object(main.__globals__['Path'], 'resolve', return_value=Path('/usr/local/lib/frodo-wifi/frodo-wifi')), \
             patch.object(os, 'execv', side_effect=SystemExit(0)) as execute:
            with self.assertRaises(SystemExit):
                main()
        execute.assert_called_once_with('/usr/bin/sudo', ['sudo', '--', '/usr/local/bin/frodo-wifi', 'doctor'])

    def test_status_json_schema_connected_and_disconnected(self):
        ns = script('frodo-wifi')
        main = ns['main']
        g = main.__globals__
        expected_keys = {
            'interface', 'state', 'wpa_state', 'ssid', 'bssid', 'freq_mhz',
            'signal_dbm', 'ipv4_addresses', 'gateways', 'recovery_active',
            'preferred_ssid', 'grace_seconds',
        }

        # Connected state with decoded non-ASCII SSID
        wpa_connected = {
            ('status',): 'wpa_state=COMPLETED\nssid=Caf\\xc3\\xa9 Wi-Fi\nbssid=aa:bb:cc:dd:ee:ff\nfreq=5180',
            ('signal_poll',): 'RSSI=-48',
        }

        def cmd_connected(*args):
            if 'addr' in args:
                return json.dumps([{'addr_info': [{'scope': 'global', 'local': '192.0.2.20'}]}])
            return json.dumps([{'gateway': '192.0.2.1'}])

        out_conn = io.StringIO()
        with patch.dict(g, load=lambda: {'interface': 'lo', 'preferred_ssid': 'Café Wi-Fi', 'grace_seconds': 30},
                        wpa=lambda *a: wpa_connected[a], command=cmd_connected, require_interface=Mock(), syslog=Mock()), \
             patch.object(g['subprocess'], 'run', return_value=subprocess.CompletedProcess(['systemctl'], 0)), \
             patch.object(os, 'geteuid', return_value=0), \
             patch.object(sys, 'argv', ['frodo-wifi', 'status', '--json']), \
             redirect_stdout(out_conn):
            main()

        parsed_conn = json.loads(out_conn.getvalue())
        self.assertEqual(set(parsed_conn.keys()), expected_keys)
        self.assertEqual(parsed_conn['state'], 'Connected')
        self.assertEqual(parsed_conn['wpa_state'], 'COMPLETED')
        self.assertEqual(parsed_conn['ssid'], 'Café Wi-Fi')
        self.assertEqual(parsed_conn['bssid'], 'aa:bb:cc:dd:ee:ff')
        self.assertEqual(parsed_conn['freq_mhz'], 5180)
        self.assertEqual(parsed_conn['signal_dbm'], -48)
        self.assertEqual(parsed_conn['ipv4_addresses'], ['192.0.2.20'])
        self.assertEqual(parsed_conn['gateways'], ['192.0.2.1'])
        self.assertIs(parsed_conn['recovery_active'], True)
        self.assertEqual(parsed_conn['preferred_ssid'], 'Café Wi-Fi')
        self.assertEqual(parsed_conn['grace_seconds'], 30)

        # Disconnected / controller unavailable state -> identical keys with null/empty defaults
        out_disc = io.StringIO()
        with patch.dict(g, load=lambda: {'interface': 'lo', 'preferred_ssid': '', 'grace_seconds': 15},
                        wpa=Mock(side_effect=RuntimeError('controller unavailable')),
                        command=Mock(return_value='[]'), require_interface=Mock(), syslog=Mock()), \
             patch.object(g['subprocess'], 'run', side_effect=OSError('no systemctl')), \
             patch.object(os, 'geteuid', return_value=0), \
             patch.object(sys, 'argv', ['frodo-wifi', 'status', '--json']), \
             redirect_stdout(out_disc):
            main()

        parsed_disc = json.loads(out_disc.getvalue())
        self.assertEqual(set(parsed_disc.keys()), expected_keys)
        self.assertEqual(parsed_disc['state'], 'controller unavailable')
        self.assertIsNone(parsed_disc['wpa_state'])
        self.assertIsNone(parsed_disc['ssid'])
        self.assertIsNone(parsed_disc['bssid'])
        self.assertIsNone(parsed_disc['freq_mhz'])
        self.assertIsNone(parsed_disc['signal_dbm'])
        self.assertEqual(parsed_disc['ipv4_addresses'], [])
        self.assertEqual(parsed_disc['gateways'], [])
        self.assertIs(parsed_disc['recovery_active'], False)
        self.assertIsNone(parsed_disc['preferred_ssid'])
        self.assertEqual(parsed_disc['grace_seconds'], 15)

    def test_scan_and_doctor_json_modes(self):
        ns = script('frodo-wifi')
        main = ns['main']
        g = main.__globals__

        # Populated scan --json (sorted strongest-first, decoded SSID + hidden SSID)
        wpa_scan = {
            ('scan',): 'OK',
            ('scan_results',): (
                'bssid / frequency / signal level / flags / ssid\n'
                '11:22:33:44:55:66\t2437\t-68\t[WPA2-PSK-CCMP]\t\n'
                'aa:bb:cc:dd:ee:ff\t5180\t-45\t[WPA2-PSK+SAE-CCMP]\tCaf\\xc3\\xa9 Wi-Fi'
            ),
        }
        out_scan = io.StringIO()
        with patch.dict(g, load=lambda: {'interface': 'lo', 'preferred_ssid': '', 'grace_seconds': 30},
                        wpa=lambda *a: wpa_scan[a], require_interface=Mock(), syslog=Mock()), \
             patch.object(g['time'], 'sleep'), \
             patch.object(os, 'geteuid', return_value=0), \
             patch.object(sys, 'argv', ['frodo-wifi', 'scan', '--json']), \
             redirect_stdout(out_scan):
            main()

        parsed_scan = json.loads(out_scan.getvalue())
        self.assertEqual(set(parsed_scan.keys()), {'interface', 'radios'})
        self.assertEqual(len(parsed_scan['radios']), 2)
        self.assertEqual(parsed_scan['radios'][0], {
            'bssid': 'aa:bb:cc:dd:ee:ff',
            'freq_mhz': 5180,
            'signal_dbm': -45,
            'flags': '[WPA2-PSK+SAE-CCMP]',
            'ssid': 'Café Wi-Fi',
        })
        self.assertEqual(parsed_scan['radios'][1]['ssid'], '')

        # Empty scan cache --json
        out_empty = io.StringIO()
        with patch.dict(g, load=lambda: {'interface': 'lo', 'preferred_ssid': '', 'grace_seconds': 30},
                        wpa=lambda *a: {'scan': 'OK', 'scan_results': 'bssid / frequency / signal level / flags / ssid'}[a[0]],
                        require_interface=Mock(), syslog=Mock()), \
             patch.object(g['time'], 'sleep'), \
             patch.object(os, 'geteuid', return_value=0), \
             patch.object(sys, 'argv', ['frodo-wifi', 'scan', '--json']), \
             redirect_stdout(out_empty):
            main()
        self.assertEqual(json.loads(out_empty.getvalue()), {'interface': 'lo', 'radios': []})

        # doctor --json (failing case returns valid JSON and exits 1)
        out_doc = io.StringIO()
        fake_checks = [
            {'name': 'check-backend', 'ok': False, 'detail': 'missing socket', 'remediation': 'start wpa_supplicant'},
            {'name': 'rfkill', 'ok': True, 'detail': 'unblocked', 'remediation': None},
        ]
        with patch.dict(g, load=lambda: {'interface': 'wlan0', 'preferred_ssid': '', 'grace_seconds': 30},
                        run_doctor=lambda: (False, fake_checks), syslog=Mock()), \
             patch.object(os, 'geteuid', return_value=0), \
             patch.object(sys, 'argv', ['frodo-wifi', 'doctor', '--json']), \
             redirect_stdout(out_doc):
            with self.assertRaises(SystemExit) as ctx:
                main()
        self.assertEqual(ctx.exception.code, 1)
        self.assertEqual(json.loads(out_doc.getvalue()), {'ok': False, 'interface': 'wlan0', 'checks': fake_checks})

    def test_known_bad_invalid_flags_and_json_combinations(self):
        for argv in (
            ['status', '--unknown-flag'],
            ['--bad-option'],
            ['menu', '--json'],
            ['logs', '--json'],
        ):
            with self.subTest(argv=argv):
                proc = subprocess.run(
                    [sys.executable, str(APP / 'frodo-wifi'), *argv],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                self.assertEqual(proc.returncode, 2)
                self.assertEqual(proc.stdout, '')
                self.assertIn('usage:', proc.stderr)
                self.assertNotIn('Traceback', proc.stderr)

    def test_sudo_reexec_forwards_json_flag(self):
        main = script('frodo-wifi')['main']
        with patch.object(sys, 'argv', ['frodo-wifi', 'status', '--json']), \
             patch.object(os, 'geteuid', return_value=1000), \
             patch.object(main.__globals__['Path'], 'resolve', return_value=Path('/usr/local/lib/frodo-wifi/frodo-wifi')), \
             patch.object(os, 'execv', side_effect=SystemExit(0)) as execute:
            with self.assertRaises(SystemExit):
                main()
        execute.assert_called_once_with('/usr/bin/sudo', ['sudo', '--', '/usr/local/bin/frodo-wifi', 'status', '--json'])
