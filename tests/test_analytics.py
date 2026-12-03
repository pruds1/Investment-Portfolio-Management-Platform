from datetime import date

import pytest

from app.services.analytics import (
    Snapshot,
    annualized_return,
    beta_alpha,
    frontier_weights,
    historical_var,
    linked_returns,
    max_drawdown,
    minimum_variance_weights,
    parametric_var,
    portfolio_moments,
    sample_covariance,
    sample_std,
    sharpe_ratio,
    tangency_weights,
    time_weighted_return,
    volatility,
    xirr,
)


def _snap(day, value, cf=0.0):
    return Snapshot(as_of=day, value=value, cash=value, invested=0.0, external_cf=cf)


def test_time_weighted_return_skips_pure_funding_day():
    snapshots = [
        _snap(date(2024, 1, 1), 100),
        _snap(date(2024, 1, 2), 110),
        _snap(date(2024, 1, 3), 160, cf=50),
        _snap(date(2024, 1, 4), 176),
    ]
    returns = [value for _, value in linked_returns(snapshots)]
    assert returns == pytest.approx([0.10, 0.0, 0.10])
    assert time_weighted_return(returns) == pytest.approx(0.21)


def test_irr_is_ten_percent_over_365_days():
    rate = xirr([(date(2025, 1, 1), -1000.0), (date(2026, 1, 1), 1100.0)])
    assert rate == pytest.approx(0.10, abs=1e-6)


def test_irr_requires_both_signs():
    assert xirr([(date(2025, 1, 1), -1000.0), (date(2025, 6, 1), -50.0)]) is None


def test_max_drawdown_peak_to_trough():
    result = max_drawdown([100, 120, 90, 95, 130, 80])
    assert result["max_drawdown"] == pytest.approx(-50 / 130)
    assert result["peak_index"] == 4
    assert result["trough_index"] == 5


def test_volatility_and_sharpe_match_hand_calculation():
    returns = [0.01, -0.005, 0.002, 0.004]
    assert sample_std(returns) == pytest.approx(0.006184658438426491)
    assert volatility(returns) == pytest.approx(0.11815773355984788)
    assert sharpe_ratio(returns, 0.0) == pytest.approx(8.495000452015205)


def test_var_historical_and_parametric():
    returns = [0.01, -0.005, 0.002, 0.004]
    assert historical_var(returns) == pytest.approx(0.00395)
    assert parametric_var(returns) == pytest.approx(1.6448536269514722 * sample_std(returns))


def test_beta_of_a_scaled_benchmark_is_the_scale():
    benchmark = [0.01, -0.02, 0.005, 0.0, 0.015]
    portfolio = [2 * value for value in benchmark]
    beta, alpha = beta_alpha(portfolio, benchmark, 0.0)
    assert beta == pytest.approx(2.0)
    assert alpha == pytest.approx(0.0, abs=1e-12)


def test_annualized_return_compounds_over_calendar_span():
    assert annualized_return(0.10, date(2025, 1, 1), date(2026, 1, 1)) == pytest.approx(0.10, abs=1e-12)


def test_sample_covariance_of_orthogonal_series():
    cov = sample_covariance(
        [
            [0.01, -0.01, 0.01, -0.01],
            [0.02, 0.02, -0.02, -0.02],
        ]
    )
    assert cov[0, 0] == pytest.approx(0.0004 / 3)
    assert cov[1, 1] == pytest.approx(0.0016 / 3)
    assert cov[0, 1] == pytest.approx(0.0, abs=1e-15)


def test_minimum_variance_and_target_frontier_weights():
    covariance = [[0.0225, 0.0], [0.0, 0.0625]]
    expected = [0.10, 0.20]
    gmv = minimum_variance_weights(covariance)
    assert gmv[0] == pytest.approx(0.7352941176470588)
    assert gmv[1] == pytest.approx(0.2647058823529412)
    weights = frontier_weights(expected, covariance, 0.15)
    assert weights[0] == pytest.approx(0.5, abs=1e-8)
    assert weights[1] == pytest.approx(0.5, abs=1e-8)
    ret, _risk = portfolio_moments(weights, expected, covariance)
    assert ret == pytest.approx(0.15, abs=1e-8)
    gmv_return, gmv_risk = portfolio_moments(gmv, expected, covariance)
    equal_return, equal_risk = portfolio_moments([0.5, 0.5], expected, covariance)
    assert gmv_risk < equal_risk
    assert gmv_return == pytest.approx(gmv[0] * 0.10 + gmv[1] * 0.20)


def test_tangency_portfolio_weights():
    covariance = [[0.0225, 0.0], [0.0, 0.0625]]
    weights = tangency_weights([0.10, 0.20], covariance, 0.0)
    assert weights[0] == pytest.approx(0.5813953488372093, abs=1e-8)
    assert sum(weights) == pytest.approx(1.0)
