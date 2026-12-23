import sys, unittest
from unittest.mock import patch
sys.path.insert(0, 'watcher')
import watcher
from watcher import (build_instance_ledger_key_xdr, decide_alert,
                     extract_wasm_hash_from_entry_xdr, strkey_decode_contract)

SAC = "CDLZFC3SYJYDZT7K67VZ75HPJVIEUVNIXF47ZG2FB2RMQQVU2HHGCYSC"
def u32(n): return n.to_bytes(4, 'big')

class WatcherTests(unittest.TestCase):
    def test_strkey(self):
        self.assertEqual(len(strkey_decode_contract(SAC)), 32)
        with self.assertRaises(ValueError): strkey_decode_contract("GABC")
    def test_key_shape(self):
        k = build_instance_ledger_key_xdr(SAC)
        self.assertEqual(len(k), 48)
        self.assertEqual(int.from_bytes(k[0:4],'big'), 6)   # CONTRACT_DATA
        self.assertEqual(int.from_bytes(k[40:44],'big'), 20) # ledger-key-contract-instance
        self.assertEqual(int.from_bytes(k[44:48],'big'), 1)  # persistent
    def test_extract_synthetic_wasm(self):
        h = bytes(range(32))
        entry = b''.join([u32(6), u32(0), u32(1), bytes(32), u32(20), u32(1),
                          u32(19), u32(0), h, u32(0)])
        self.assertEqual(extract_wasm_hash_from_entry_xdr(entry), h.hex())
    def test_extract_stellar_asset_rejected(self):
        entry = b''.join([u32(6), u32(0), u32(1), bytes(32), u32(20), u32(1),
                          u32(19), u32(1), u32(0)])
        with self.assertRaises(ValueError): extract_wasm_hash_from_entry_xdr(entry)
    def test_decide(self):
        self.assertFalse(decide_alert(None, 'aa'))
        self.assertFalse(decide_alert('aa', 'AA'))
        self.assertTrue(decide_alert('aa', 'bb'))
    def test_attest_command_includes_observed_ledger(self):
        # Regression: registry attest() requires observed_ledger (u32);
        # the CLI invocation used to omit it and would fail on-chain.
        with patch.object(watcher.subprocess, 'run') as run:
            watcher._invoke_attest('CREG', 'watcher', SAC, 'ab' * 32, 12345)
        cmd = run.call_args[0][0]
        self.assertIn('--observed-ledger', cmd)
        self.assertEqual(cmd[cmd.index('--observed-ledger') + 1], '12345')
        self.assertEqual(cmd[cmd.index('--wasm-hash') + 1], 'ab' * 32)
if __name__ == '__main__': unittest.main()
