import json
import os
from pathlib import Path
import tempfile
import unittest
from urllib.parse import parse_qs, urlsplit

from test_runtime_audit import function, shell


class ZteSmsRequest(unittest.TestCase):
    def test_locked_panel_is_not_an_empty_inbox(self):
        helpers = '\n'.join(function(name, 'hilink.sh') for name in ('_zte_sms_parse', 'zte_sms_list'))
        source = helpers + r'''
_hl_path() { printf '%s' "$1"; }
_addr_for() { echo 192.0.2.1; }
_zte_login() { echo login >> "$READY.calls"; [ "$ALLOW" = 1 ] && touch "$READY"; }
_zte_sms_fetch() {
    if [ ! -f "$READY" ]; then echo '{"messages":""}'
    elif [ "$2" = 1 ]; then echo '{"messages": []}'
    else echo '{"messages": [{"id": "6", "tag": "1", "number": "000", "content": "0041"}, {"id":"7","tag":"0","content":"0042"}]}'
    fi
}
zte_sms_list in 1-2
'''
        with tempfile.TemporaryDirectory() as folder:
            env = dict(os.environ, READY=os.path.join(folder, 'ready'))
            calls = Path(folder, 'ready.calls')
            denied = shell(source, dict(env, ALLOW='0'))
            self.assertNotEqual(denied.returncode, 0)
            self.assertIn('error', json.loads(denied.stdout))
            self.assertEqual(calls.read_text().splitlines(), ['login'])
            allowed = shell(source, dict(env, ALLOW='1'))
            self.assertEqual(allowed.returncode, 0)
            self.assertEqual(calls.read_text().splitlines(), ['login', 'login'])
            self.assertEqual([x['content'] for x in json.loads(allowed.stdout)['msg']], ['A', 'B'])
            self.assertEqual(shell(source, env).stderr, '')
            self.assertEqual(calls.read_text().splitlines(), ['login', 'login'])

    def test_sms_list_and_other_reads_on_both_api_paths(self):
        with tempfile.TemporaryDirectory() as cache:
            source = r'''
_srcip_for() { echo 192.168.100.2; }
_zte_getpath() { echo "$API_PATH"; }
curl() { printf '%s\n' "$@"; }
UA=5gmodem
''' + function('_hl_src', 'hilink.sh') + '\n' + function('_zte_get', 'hilink.sh') + '\n' + function('_zte_sms_fetch', 'hilink.sh') + r'''
case "$COMMAND" in
 fetch) _zte_sms_fetch 192.168.100.1 "$STORE" ;;
 *) _zte_get 192.168.100.1 "$COMMAND" ;;
esac
'''
            for path in ('reqproc/proc_get', 'goform/goform_get_cmd_process'):
                for command in ('fetch', 'sms_data_total', 'sms_capacity_info',
                                'modem_main_state,lte_rsrp', 'sms_data_total_extra'):
                    for store in ('0', '1'):
                        with self.subTest(path=path, command=command, store=store):
                            result = shell(source, dict(os.environ, CACHE_DIR=cache,
                                API_PATH=path, COMMAND=command, STORE=store))
                            self.assertEqual(result.returncode, 0, result.stderr)
                            args = result.stdout.splitlines()
                            url = urlsplit(args[-1])
                            query = parse_qs(url.query)
                            self.assertEqual(url.path, '/' + path)
                            self.assertEqual(query['isTest'], ['false'])
                            self.assertIn('Referer: http://192.168.100.1/index.html', args)
                            self.assertIn('X-Requested-With: XMLHttpRequest', args)
                            self.assertEqual(args[args.index('--interface') + 1], '192.168.100.2')
                            is_sms = command in ('fetch', 'sms_data_total')
                            self.assertEqual('multi_data' in query, not is_sms)
                            if not is_sms:
                                self.assertEqual(query['multi_data'], ['1'])
                            self.assertEqual(query['cmd'], ['sms_data_total' if command == 'fetch' else command])
                            if command == 'fetch':
                                self.assertEqual(query['mem_store'], [store])
                                self.assertEqual(query['page'], ['0'])
                                self.assertEqual(query['data_per_page'], ['100'])
                                self.assertEqual(query['tags'], ['10'])
                                self.assertEqual(query['order_by'], ['order by id desc'])


if __name__ == '__main__':
    unittest.main()
