import numpy as np
import datetime as dt

from django.test import SimpleTestCase

from goalies.modeling.bayes import age_basis, to_points
from goalies.sources.load import CELL_RE, ID_RE, norm_name, norm_team


class DriftMathTests(SimpleTestCase):
    def test_closed_form_ar1_matches_recursion(self):
        """The O(n) cumulative-sum version used in the model must equal the plain AR(1) loop."""
        rng = np.random.default_rng(0)
        rho, sd = 0.7, 0.03
        lengths = [1, 5, 12, 3]
        local_t = np.concatenate([np.arange(n) for n in lengths]).astype(float)
        seg_start = np.concatenate([[sum(lengths[:i])] * n for i, n in enumerate(lengths)])
        z = rng.standard_normal(len(local_t))
        e = sd * z
        a = e * rho ** (-local_t)
        cs = np.cumsum(a)
        closed = (cs - (cs[seg_start] - a[seg_start])) * rho ** local_t
        loop = np.zeros_like(e)
        for k in range(len(e)):
            loop[k] = e[k] if local_t[k] == 0 else rho * loop[k - 1] + e[k]
        np.testing.assert_allclose(closed, loop, atol=1e-12)


class UnitTests(SimpleTestCase):
    def test_points_conversion(self):
        # zero talent = zero points; 10% fewer goals when an average goalie allows 0.09/shot = +0.9 points
        self.assertAlmostEqual(float(to_points(0.0, 0.09)), 0.0)
        self.assertAlmostEqual(float(to_points(-np.log(0.9), 0.09)), 0.9, places=6)

    def test_age_basis_centered_at_28(self):
        np.testing.assert_allclose(age_basis(28), [0, 0, 0])
        self.assertGreater(age_basis(36)[2], 0)   # late-career decline term switches on after 32


class SourceParsingTests(SimpleTestCase):
    def test_name_normalisation(self):
        self.assertEqual(norm_name("Marc-André Fleury"), norm_name("Marc-Andre Fleury"))
        self.assertEqual(norm_name("Mads Søgaard"), norm_name("Mads Sogaard"))

    def test_team_codes(self):
        self.assertEqual(norm_team("T.B"), "TBL")
        self.assertEqual(norm_team("VEG"), "VGK")

    def test_hockeyref_row(self):
        row = ('<td class="left " data-append-csv="helleco01" data-stat="name_display" >'
               '<a href="/players/h/helleco01.html">Connor Hellebuyck</a></td>'
               '<td class="right " data-stat="goalie_games" ><strong>63</strong></td>')
        self.assertEqual(ID_RE.search(row).group(1), "helleco01")
        cells = dict(CELL_RE.findall(row))
        self.assertIn("63", cells["goalie_games"])


class ValueMathTests(SimpleTestCase):
    def test_points_round_trip(self):
        """The simulator turns a team's save-% points back into the model's log scale; it must invert to_points."""
        r = 0.105
        for pts in (-1.2, -0.3, 0.4, 1.5):
            x = -np.log(1 - pts / (100 * r))
            self.assertAlmostEqual(float(to_points(x, r)), pts, places=9)

    def test_wins_above_replacement(self):
        """+1.0 point over replacement on 1,500 shots = 15 goals = 2.5 wins at 6 goals per win."""
        pts, repl, shots, gpw = 0.76, -0.24, 1500, 6.0
        self.assertAlmostEqual(shots * (pts - repl) / 100 / gpw, 2.5)

    def test_contract_years_and_cap(self):
        from goalies.models import Contract
        c = Contract(cap_hit_m=0.965, end_season=2026, next_cap_hit_m=5.36, next_end_season=2029)
        self.assertEqual(c.seasons_remaining(2026), [2026, 2027, 2028, 2029])
        self.assertEqual(c.cap_hit_for(2026), 0.965)
        self.assertEqual(c.cap_hit_for(2027), 5.36)
        self.assertIsNone(c.cap_hit_for(2030))

    def test_age_uses_feb_1(self):
        from goalies.models import Goalie
        g = Goalie(nhl_id=1, name="x", birth_date=dt.date(1995, 12, 30))
        self.assertEqual(g.age_on(2026), 31)            # 31 on Feb 1, 2027
        g.birth_date = dt.date(1996, 2, 2)
        self.assertEqual(g.age_on(2026), 30)            # turns 31 the day after
