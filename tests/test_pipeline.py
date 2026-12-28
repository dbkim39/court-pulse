"""Unit tests for scoring, encryption, Fantrax API scrubbing, and CSV parsing."""

from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from crypto_util import decrypt_payload, encrypt_payload
from fantrax import FantraxClient, FantraxError, load_rosters_from_csv
from scoring import compute_fpts, normalize_name, semi_weekly_windows, summarize_player


class TestCrypto(unittest.TestCase):
    def test_python_roundtrip(self) -> None:
        sample = {"hello": "world", "players": [{"name": "Nikola Jokić", "fp": 5.42}]}
        env = encrypt_payload(sample, "poolside-secret-99", iterations=10_000)
        self.assertEqual(env["v"], 1)
        self.assertNotIn("Jokic", json.dumps(env))
        self.assertEqual(decrypt_payload(env, "poolside-secret-99"), sample)

    def test_wrong_passcode_fails(self) -> None:
        env = encrypt_payload({"x": 1}, "correct-pass", iterations=10_000)
        with self.assertRaises(Exception):
            decrypt_payload(env, "wrong-pass")

    def test_browser_webcrypto_interop(self) -> None:
        """Verify Node's Web Crypto API (identical to browser SubtleCrypto) decrypts Python ciphertext."""
        sample = {"meta": {"ok": True}, "players": [{"id": "1", "name": "Luka Dončić", "fp7": 4.88}]}
        env = encrypt_payload(sample, "test-pass-123", iterations=10_000)
        js_code = f"""
        const fs = require('fs');
        const vm = require('vm');
        const cryptoSrc = fs.readFileSync({json.dumps(str(ROOT / 'docs/js/crypto.js'))}, 'utf8');
        const sandbox = {{ window: {{}}, crypto: globalThis.crypto, TextEncoder, TextDecoder, atob }};
        vm.runInNewContext(cryptoSrc, sandbox);
        sandbox.window.CourtCrypto.decryptEnvelope({json.dumps(env)}, 'test-pass-123')
          .then(res => console.log(JSON.stringify(res)))
          .catch(err => {{ console.error(err); process.exit(1); }});
        """
        proc = subprocess.run(["node", "-e", js_code], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(proc.stdout.strip()), sample)


class TestScoring(unittest.TestCase):
    def test_custom_scoring_formula(self) -> None:
        weights = {
            "ast": 0.17, "blk": 0.25, "fga": -0.08, "fgm": 0.25,
            "fta": -0.17, "ftm": 0.25, "pts": 0.08, "reb": 0.10,
            "stl": 0.17, "tpm": 0.08, "to": -0.17,
        }
        line = {
            "pts": 20, "reb": 8, "ast": 6, "stl": 2, "blk": 1, "to": 2,
            "fgm": 8, "fga": 15, "tpm": 2, "ftm": 2, "fta": 3,
        }
        expected = (
            20 * 0.08 + 8 * 0.10 + 6 * 0.17 + 2 * 0.17 + 1 * 0.25 - 2 * 0.17
            + 8 * 0.25 - 15 * 0.08 + 2 * 0.08 + 2 * 0.25 - 3 * 0.17
        )
        self.assertAlmostEqual(compute_fpts(line, weights), round(expected, 4), places=4)

    def test_normalize_name_handles_diacritics_and_suffixes(self) -> None:
        self.assertEqual(normalize_name("Luka Dončić"), "luka doncic")
        self.assertEqual(normalize_name("Kevin Porter Jr."), "kevin porter")
        self.assertEqual(normalize_name("Trey Murphy III"), "trey murphy")

    def test_semi_weekly_windows(self) -> None:
        mon = dt.date(2026, 12, 28)
        w = semi_weekly_windows(mon)
        self.assertEqual(w["current"]["start"], "2026-12-28")
        self.assertEqual(w["current"]["end"], "2026-12-31")
        self.assertEqual(w["next"]["start"], "2027-01-01")
        self.assertEqual(w["next"]["end"], "2027-01-03")

        fri = dt.date(2026, 12, 25)
        wf = semi_weekly_windows(fri)
        self.assertEqual(wf["current"]["start"], "2026-12-25")
        self.assertEqual(wf["current"]["end"], "2026-12-27")
        self.assertEqual(wf["next"]["start"], "2026-12-28")
        self.assertEqual(wf["next"]["end"], "2026-12-31")

    def test_summarize_player_projection(self) -> None:
        weights = {"pts": 0.10}
        today = dt.date(2026, 12, 28)
        windows = semi_weekly_windows(today)
        games = [
            {"date": "2026-12-27", "min": 32, "pts": 30, "opp": "BOS"},
            {"date": "2026-12-25", "min": 30, "pts": 20, "opp": "MIA"},
            {"date": "2026-12-01", "min": 20, "pts": 10, "opp": "NYK"},
        ]
        sched = {"LAL": ["2026-12-29", "2026-12-31", "2027-01-02"]}
        res = summarize_player("99", {"name": "Test Guard", "team": "LAL", "pos": "SG"}, games, weights, today, sched, windows)
        self.assertEqual(res["sFp"], 2.0)
        self.assertEqual(res["fp7"], 2.5)
        self.assertEqual(res["gCurr"], 2)
        self.assertEqual(res["gNext"], 1)
        # ((2.0 + 2.5)/2) * 2 = 4.5
        self.assertAlmostEqual(res["pCurr"], 4.5, places=2)


class TestFantrax(unittest.TestCase):
    def test_api_key_sent_in_post_body_and_scrubbed_on_error(self) -> None:
        secret = "SUPER_SECRET_KEY_XYZ"
        client = FantraxClient(api_key=secret, league_id="L123")

        captured = {}

        def fake_urlopen(req, timeout=25):
            captured["method"] = req.get_method()
            captured["url"] = req.full_url
            captured["body"] = json.loads(req.data.decode("utf-8"))
            raise RuntimeError(f"boom {secret}")

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            try:
                client.get_team_rosters()
            except Exception:
                pass

        self.assertEqual(captured["method"], "POST")
        self.assertNotIn(secret, captured["url"])
        self.assertEqual(captured["body"]["apiKey"], secret)

        # Verify FantraxError scrubs secret
        self.assertNotIn(secret, client._scrub(f"leak {secret} here"))

    def test_csv_parser(self) -> None:
        csv_text = "Player,Position,Status,Salary\n\"Brunson, Jalen\",G,TeamA,30\nFree Guy,F,FA,1\n"
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "export.csv"
            p.write_text(csv_text, encoding="utf-8")
            snap = load_rosters_from_csv(p)
            self.assertIn("jalen brunson", snap["rostered"])
            self.assertNotIn("free guy", snap["rostered"])


if __name__ == "__main__":
    unittest.main()
