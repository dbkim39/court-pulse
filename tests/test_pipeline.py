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
        self.assertEqual(res["dCurr"], ["Tue", "Thu"])
        self.assertEqual(res["dNext"], ["Sat"])
        self.assertFalse(res["b2bCurr"])
        # ((2.0 + 2.5)/2) * 2 = 4.5
        self.assertAlmostEqual(res["pCurr"], 4.5, places=2)

    def test_b2b_detection(self) -> None:
        weights = {"pts": 0.10}
        today = dt.date(2026, 12, 28)
        windows = semi_weekly_windows(today)
        games = [{"date": "2026-12-27", "min": 30, "pts": 20, "opp": "LAC"}]
        sched = {"PHI": ["2026-12-29", "2026-12-30", "2027-01-01"]}
        res = summarize_player("21", {"name": "Big Man", "team": "PHI", "pos": "C"}, games, weights, today, sched, windows)
        self.assertTrue(res["b2bCurr"])
        self.assertFalse(res["b2bNext"])
        self.assertEqual(res["dCurr"], ["Tue", "Wed"])


class TestOptimizer(unittest.TestCase):
    def test_js_optimizer_slots_sorting_overrides_and_swaps(self) -> None:
        roster = [
            {"id": "1", "name": "Alpha Guard", "pos": ["G"], "sFp": 4.0, "fp7": 4.0, "blend": 4.0, "gCurr": 2, "gNext": 2, "dCurr": ["Tue", "Thu"], "dNext": ["Fri", "Sun"], "b2bCurr": False, "b2bNext": False, "fxSlot": "ACTIVE", "inj": None},
            {"id": "2", "name": "Zeta Guard", "pos": ["G"], "sFp": 3.5, "fp7": 3.5, "blend": 3.5, "gCurr": 2, "gNext": 2, "dCurr": ["Tue", "Thu"], "dNext": ["Fri", "Sun"], "b2bCurr": False, "b2bNext": False, "fxSlot": "RESERVE", "inj": None},
            {"id": "3", "name": "Beta Guard", "pos": ["G"], "sFp": 3.0, "fp7": 3.0, "blend": 3.0, "gCurr": 2, "gNext": 2, "dCurr": ["Tue", "Thu"], "dNext": ["Fri", "Sun"], "b2bCurr": False, "b2bNext": False, "fxSlot": "ACTIVE", "inj": None},
            {"id": "4", "name": "Gamma Guard", "pos": ["G"], "sFp": 2.8, "fp7": 2.8, "blend": 2.8, "gCurr": 2, "gNext": 2, "dCurr": ["Tue", "Thu"], "dNext": ["Fri", "Sun"], "b2bCurr": False, "b2bNext": False, "fxSlot": "ACTIVE", "inj": None},
            {"id": "5", "name": "Delta Wing", "pos": ["G", "F"], "sFp": 3.8, "fp7": 3.8, "blend": 3.8, "gCurr": 2, "gNext": 2, "dCurr": ["Tue", "Thu"], "dNext": ["Fri", "Sun"], "b2bCurr": False, "b2bNext": False, "fxSlot": "ACTIVE", "inj": None},
            {"id": "6", "name": "Echo Wing", "pos": ["F"], "sFp": 3.4, "fp7": 3.4, "blend": 3.4, "gCurr": 2, "gNext": 2, "dCurr": ["Tue", "Thu"], "dNext": ["Fri", "Sun"], "b2bCurr": False, "b2bNext": False, "fxSlot": "ACTIVE", "inj": None},
            {"id": "7", "name": "Foxtrot Fwd", "pos": ["F"], "sFp": 3.2, "fp7": 3.2, "blend": 3.2, "gCurr": 2, "gNext": 2, "dCurr": ["Tue", "Thu"], "dNext": ["Fri", "Sun"], "b2bCurr": False, "b2bNext": False, "fxSlot": "ACTIVE", "inj": None},
            {"id": "8", "name": "Hotel Fwd", "pos": ["F"], "sFp": 2.6, "fp7": 2.6, "blend": 2.6, "gCurr": 2, "gNext": 2, "dCurr": ["Tue", "Thu"], "dNext": ["Fri", "Sun"], "b2bCurr": False, "b2bNext": False, "fxSlot": "ACTIVE", "inj": None},
            {"id": "9", "name": "India Big", "pos": ["F", "C"], "sFp": 5.0, "fp7": 5.0, "blend": 5.0, "gCurr": 2, "gNext": 2, "dCurr": ["Tue", "Thu"], "dNext": ["Fri", "Sun"], "b2bCurr": False, "b2bNext": False, "fxSlot": "ACTIVE", "inj": None},
            {"id": "10", "name": "Juliet Center", "pos": ["C"], "sFp": 3.1, "fp7": 3.1, "blend": 3.1, "gCurr": 2, "gNext": 2, "dCurr": ["Tue", "Thu"], "dNext": ["Fri", "Sun"], "b2bCurr": False, "b2bNext": False, "fxSlot": "ACTIVE", "inj": None},
            {"id": "11", "name": "Kilo Guard", "pos": ["G"], "sFp": 2.5, "fp7": 2.5, "blend": 2.5, "gCurr": 2, "gNext": 2, "dCurr": ["Tue", "Thu"], "dNext": ["Fri", "Sun"], "b2bCurr": False, "b2bNext": False, "fxSlot": "ACTIVE", "inj": None},
            {"id": "12", "name": "Lima Guard", "pos": ["G"], "sFp": 2.4, "fp7": 2.4, "blend": 2.4, "gCurr": 2, "gNext": 2, "dCurr": ["Tue", "Thu"], "dNext": ["Fri", "Sun"], "b2bCurr": False, "b2bNext": False, "fxSlot": "ACTIVE", "inj": None},
            {"id": "13", "name": "Mike Bench", "pos": ["G"], "sFp": 1.5, "fp7": 1.5, "blend": 1.5, "gCurr": 1, "gNext": 2, "dCurr": ["Tue"], "dNext": ["Fri", "Sun"], "b2bCurr": False, "b2bNext": False, "fxSlot": "ACTIVE", "inj": None},
            {"id": "14", "name": "Oscar Injured", "pos": ["C"], "sFp": 4.5, "fp7": 4.5, "blend": 4.5, "gCurr": 2, "gNext": 2, "dCurr": ["Tue", "Wed"], "dNext": ["Fri", "Sun"], "b2bCurr": True, "b2bNext": False, "fxSlot": "RESERVE", "inj": {"status": "Out", "note": "Ankle"}},
        ]
        js_code = f"""
        const fs = require('fs');
        const vm = require('vm');
        const src = fs.readFileSync({json.dumps(str(ROOT / 'docs/js/optimizer.js'))}, 'utf8');
        const sandbox = {{ window: {{}} }};
        vm.runInNewContext(src, sandbox);
        const res1 = sandbox.window.CourtOptimizer.optimizeLineup({json.dumps(roster)}, 'curr', {{}});
        const res2 = sandbox.window.CourtOptimizer.optimizeLineup({json.dumps(roster)}, 'curr', {{ '14': 1 }});
        console.log(JSON.stringify({{ res1, res2 }}));
        """
        proc = subprocess.run(["node", "-e", js_code], capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout.strip())
        res1 = out["res1"]
        res2 = out["res2"]

        # Exact 4G, 4F, 2C, 2UT
        slots = [x["slot"] for x in res1["starters"]]
        self.assertEqual(slots, ["G", "G", "G", "G", "F", "F", "F", "F", "C", "C", "UT", "UT"])
        # OUT player (id 14) defaults to 0g and sits on bench
        starter_ids = {x["id"] for x in res1["starters"]}
        self.assertNotIn("14", starter_ids)
        # Swap diff: Zeta Guard (2) IN for Mike Bench (13) OUT
        self.assertEqual([x["id"] for x in res1["toStart"]], ["2"])
        self.assertEqual([x["id"] for x in res1["toBench"]], ["13"])
        self.assertGreater(res1["projGain"], 0)
        # Overriding Oscar Injured (14) to 1g -> 4.5 pts puts him ahead of Lima Guard (4.8? no, 4.5 < 4.8 so still bench)
        self.assertEqual([x["effGames"] for x in res2["bench"] if x["id"] == "14"], [1])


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


class TestEspnInjuries(unittest.TestCase):
    def test_fetch_injuries_extracts_id_from_profile_link_and_name(self) -> None:
        from espn_nba import fetch_injuries

        fake_payload = {
            "injuries": [
                {
                    "id": "25",
                    "injuries": [
                        {
                            "status": "Out",
                            "shortComment": "Out following left ankle surgery.",
                            "details": {"returnDate": "2027-03-01"},
                            "athlete": {
                                "displayName": "Sample Star",
                                "links": [{"href": "https://www.espn.com/nba/player/_/id/4593803/sample-star"}],
                            },
                        }
                    ],
                }
            ]
        }
        with mock.patch("espn_nba._http_get_json", return_value=fake_payload):
            by_id, by_name = fetch_injuries()

        self.assertIn("4593803", by_id)
        self.assertEqual(by_id["4593803"]["status"], "Out")
        self.assertIn("2027-03-01", by_id["4593803"]["note"])
        self.assertIn("sample star", by_name)


if __name__ == "__main__":
    unittest.main()
