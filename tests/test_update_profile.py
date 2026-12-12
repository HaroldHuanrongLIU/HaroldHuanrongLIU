import io
import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError
from xml.etree import ElementTree as ET

from scripts import update_profile as profile


NOW = datetime(2026, 11, 12, 14, 48, tzinfo=timezone.utc)
ROOT = Path(__file__).resolve().parents[1]
SVG = "{http://www.w3.org/2000/svg}"


class ProfileTests(unittest.TestCase):
    def test_age_handles_calendar_boundaries(self):
        cases = [
            (date(2021, 4, 23), date(2026, 11, 12), "5y 6m 20d"),
            (date(2024, 2, 29), date(2025, 2, 28), "1y 0m 0d"),
            (date(2025, 1, 31), date(2025, 3, 1), "0y 1m 1d"),
        ]
        for created, today, expected in cases:
            with self.subTest(created=created, today=today):
                self.assertEqual(profile.account_age(created, today), expected)

    def test_contribution_count_accepts_markup_spacing_and_zero(self):
        self.assertEqual(profile.parse_contributions(
            '<h2>2,741\n <span>contributions</span> in the last year</h2>'), 2741)
        self.assertEqual(profile.parse_contributions(
            '<h2>0 contributions in the last year</h2>'), 0)
        self.assertEqual(profile.parse_contributions(
            '<h2>1 contribution in the last year</h2>'), 1)

    def test_missing_contribution_count_is_not_a_zero(self):
        with self.assertRaises(ValueError):
            profile.parse_contributions('<html>Please sign in</html>')

    def test_all_pages_count_forks_separately_without_fork_stars(self):
        page_one = [{"id": i, "fork": False, "stargazers_count": 2}
                    for i in range(100)]
        responses = {
            "https://api.github.com/users/example": {
                "created_at": "2021-04-23T04:18:05Z", "followers": 19},
            "https://api.github.com/users/example/repos?type=owner&per_page=100&page=1": page_one,
            "https://api.github.com/users/example/repos?type=owner&per_page=100&page=2": [
                {"id": 100, "fork": True, "stargazers_count": 900}],
            "https://github.com/users/example/contributions":
                '<h2>2,741 contributions in the last year</h2>',
        }

        def respond(request, timeout):
            self.assertEqual(timeout, 30)
            if request.full_url.startswith("https://api.github.com/"):
                self.assertEqual(request.get_header("Authorization"), "Bearer synthetic-token")
            else:
                self.assertIsNone(request.get_header("Authorization"))
            value = responses[request.full_url]
            return io.BytesIO((value if isinstance(value, str) else json.dumps(value)).encode())

        with patch.object(profile, "urlopen", side_effect=respond):
            stats = profile.collect_stats("example", NOW, "synthetic-token")
        self.assertEqual(stats["repos"], 100)
        self.assertEqual(stats["forks"], 1)
        self.assertEqual(stats["stars"], 200)
        self.assertEqual(stats["followers"], 19)
        self.assertEqual(stats["contributions"], 2741)

    def test_refresh_failure_preserves_existing_artifacts(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "assets").mkdir()
            (root / "profile.json").write_text('{"username":"example"}')
            paths = [root / "assets" / name for name in
                     ("profile-dark.svg", "profile-light.svg", "profile-dark-mobile.svg",
                      "profile-light-mobile.svg", "github-stats.json")]
            for path in paths:
                path.write_text("previous snapshot")
            with patch.object(profile, "urlopen", side_effect=URLError("offline")):
                with self.assertRaises(URLError):
                    profile.update(root)
            self.assertEqual([path.read_text() for path in paths], ["previous snapshot"] * 5)

    def test_generated_cards_escape_text_and_include_zero_statistics(self):
        config = {
            "username": "example", "header": "name<&>", "name": "A & B",
            "subtitle": "Research <lab>",
            "fields": [["OS", "A & B <test>"]],
            "contact": [["Website", "example.com"]],
        }
        avatar = {"cols": 2, "rows": 1, "rgb": [0, 0, 0, 255, 255, 255]}
        stats = {"created_at": "2021-04-23T04:18:05Z", "as_of": NOW.isoformat(),
                 "repos": 0, "forks": 0, "stars": 0, "followers": 0, "contributions": 0}
        for theme in ("dark", "light"):
            with self.subTest(theme=theme):
                card = profile.render_card(config, avatar, stats, theme)
                tree = ET.fromstring(card)
                texts = ["".join(node.itertext()) for node in tree.iter(SVG + "text")]
                self.assertIn("name<&> ~ % whoami", texts)
                self.assertIn("A & B", texts)
                self.assertIn("Research <lab>", texts)
                self.assertIn("A & B <test>", texts)
                self.assertIn("5y 6m 20d", texts)
                self.assertIn("2026-11-12 22:48 UTC+8", texts)
                self.assertEqual(texts.count("0"), 5)
                self.assertIn("Forks", texts)
                self.assertEqual(tree.get("viewBox"), "0 0 985 560")
                self.assertNotIn("<script", card)

    def test_identity_fields_and_statistics_across_layouts(self):
        config = json.loads((ROOT / "profile.json").read_text())
        avatar = json.loads((ROOT / "assets/avatar.json").read_text())
        stats = {"created_at": "2021-04-23T04:18:05Z", "as_of": NOW.isoformat(),
                 "repos": 7, "forks": 356, "stars": 5, "followers": 19, "contributions": 2741}
        for mobile in (False, True):
            with self.subTest(mobile=mobile):
                card = profile.render_card(config, avatar, stats, "dark", mobile=mobile)
                tree = ET.fromstring(card)
                self.assertEqual(tree.get("viewBox"), "0 0 420 1100" if mobile else "0 0 985 560")
                self.assertIsNone(tree.find(".//" + SVG + "script"))
                positions = [("".join(node.itertext()), float(node.attrib["y"]))
                             for node in tree.iter(SVG + "text")]
                rows = dict(positions)
                self.assertLess(rows[config["header"] + " ~ % whoami"], rows[config["name"]])
                self.assertLess(rows[config["name"]], rows[config["subtitle"]])
                self.assertLess(rows[config["subtitle"]], rows["OS"])
                for key, value in [("Programming", "GPT"), ("Markup", "LaTeX, Markdown, HTML"),
                                   ("Spoken", "ENG"), *config["contact"],
                                   ("GitHub", "2026-11-12 22:48 UTC+8"), ("Repos", "7"),
                                   ("Forks", "356"), ("Stars", "5"), ("Followers", "19"),
                                   ("Contributions.1y", "2,741"), ("Uptime", "5y 6m 20d")]:
                    # GitHub appears both as a contact label and a section heading.
                    self.assertIn((key, rows[value]), positions)
                self.assertEqual(rows["Repos"] == rows["Forks"], not mobile)

    def test_long_mobile_value_wraps_before_the_next_row(self):
        config = json.loads((ROOT / "profile.json").read_text())
        config["fields"] = [["Long label", "A value spanning the next line"], ["IDE", "Editor"]]
        avatar = json.loads((ROOT / "assets/avatar.json").read_text())
        stats = json.loads((ROOT / "assets/github-stats.json").read_text())
        card = profile.render_card(config, avatar, stats, "dark", mobile=True)
        tree = ET.fromstring(card)
        rows = {node.text: float(node.attrib["y"]) for node in tree.iter(SVG + "text")}
        self.assertLess(rows["Long label"], rows["A value spanning the next line"])
        self.assertLess(rows["A value spanning the next line"], rows["IDE"])


if __name__ == "__main__":
    unittest.main()
