"""Unit conversion shared by the model and the website (numpy only, so the website stays light)."""
import numpy as np


def to_points(theta_rel, r):
    """log-scale talent relative to league -> save-% points above league average.

    r = goals a league-average goalie allows per shot on goal (1 - league save %).
    He allows r per shot; a goalie better by theta_rel allows r * e^-theta_rel; the gap per 100 shots
    is the save-% points."""
    return 100.0 * r * (1.0 - np.exp(-theta_rel))
