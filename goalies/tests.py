import numpy as np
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
        # zero talent = zero points; 10% fewer goals at 0.09 xG/shot ~ +0.86 points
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
