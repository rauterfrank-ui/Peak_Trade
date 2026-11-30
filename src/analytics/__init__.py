"""Public analytics helpers, loaded when their caller requests them."""

from importlib import import_module

_EXPORTS = {
    "load_experiments_df_leaderboard": ("leaderboard", "load_experiments_df"),
    "build_standard_leaderboards": ("leaderboard", "build_standard_leaderboards"),
    "load_experiments": ("notebook_helpers", "load_experiments"),
    "filter_experiments": ("notebook_helpers", "filter_experiments"),
    "describe_metric_distribution": ("notebook_helpers", "describe_metric_distribution"),
    "load_sweep": ("notebook_helpers", "load_sweep"),
    "sweep_scatter": ("notebook_helpers", "sweep_scatter"),
    "sweep_heatmap": ("notebook_helpers", "sweep_heatmap"),
    "filter_portfolio_runs": ("notebook_helpers", "filter_portfolio_runs"),
    "top_portfolios": ("notebook_helpers", "top_portfolios"),
    "print_headline": ("notebook_helpers", "print_headline"),
    "RiskPolicy": ("risk_monitor", "RiskPolicy"),
    "load_experiments_df_risk": ("risk_monitor", "load_experiments_df"),
    "filter_by_lookback": ("risk_monitor", "filter_by_lookback"),
    "annotate_runs_with_risk": ("risk_monitor", "annotate_runs_with_risk"),
    "aggregate_strategy_risk": ("risk_monitor", "aggregate_strategy_risk"),
    "aggregate_portfolio_risk": ("risk_monitor", "aggregate_portfolio_risk"),
    "StrategySummary": ("experiments_analysis", "StrategySummary"),
    "PortfolioSummary": ("experiments_analysis", "PortfolioSummary"),
    "SweepSummary": ("experiments_analysis", "SweepSummary"),
    "MarketScanSummary": ("experiments_analysis", "MarketScanSummary"),
    "load_experiments_df_filtered": ("experiments_analysis", "load_experiments_df_filtered"),
    "filter_backtest_runs": ("experiments_analysis", "filter_backtest_runs"),
    "filter_portfolio_backtest_runs": ("experiments_analysis", "filter_portfolio_backtest_runs"),
    "filter_sweeps": ("experiments_analysis", "filter_sweeps"),
    "filter_market_scans": ("experiments_analysis", "filter_market_scans"),
    "summarize_strategies": ("experiments_analysis", "summarize_strategies"),
    "summarize_portfolios": ("experiments_analysis", "summarize_portfolios"),
    "summarize_sweeps": ("experiments_analysis", "summarize_sweeps"),
    "summarize_market_scans": ("experiments_analysis", "summarize_market_scans"),
    "top_runs_by_metric": ("experiments_analysis", "top_runs_by_metric"),
    "compare_strategies": ("experiments_analysis", "compare_strategies"),
    "write_markdown_report": ("experiments_analysis", "write_markdown_report"),
    "write_portfolio_markdown_report": ("experiments_analysis", "write_portfolio_markdown_report"),
    "write_top_runs_markdown_report": ("experiments_analysis", "write_top_runs_markdown_report"),
    "PortfolioComponentCandidate": ("portfolio_builder", "PortfolioComponentCandidate"),
    "PortfolioCandidate": ("portfolio_builder", "PortfolioCandidate"),
    "select_top_sweep_components": ("portfolio_builder", "select_top_sweep_components"),
    "select_top_market_scan_components": ("portfolio_builder", "select_top_market_scan_components"),
    "build_portfolio_candidates_from_sweeps_and_scans": (
        "portfolio_builder",
        "build_portfolio_candidates_from_sweeps_and_scans",
    ),
    "build_multiple_portfolio_candidates": (
        "portfolio_builder",
        "build_multiple_portfolio_candidates",
    ),
    "write_portfolio_candidate_to_toml": ("portfolio_builder", "write_portfolio_candidate_to_toml"),
    "format_portfolio_candidate_summary": (
        "portfolio_builder",
        "format_portfolio_candidate_summary",
    ),
    "ExperimentFilter": ("explorer", "ExperimentFilter"),
    "ExperimentSummary": ("explorer", "ExperimentSummary"),
    "RankedExperiment": ("explorer", "RankedExperiment"),
    "SweepOverview": ("explorer", "SweepOverview"),
    "ExperimentExplorer": ("explorer", "ExperimentExplorer"),
    "get_explorer": ("explorer", "get_explorer"),
    "quick_list": ("explorer", "quick_list"),
    "quick_rank": ("explorer", "quick_rank"),
    "quick_sweep_summary": ("explorer", "quick_sweep_summary"),
    "RegimeConfig": ("regimes", "RegimeConfig"),
    "RegimeLabel": ("regimes", "RegimeLabel"),
    "RegimeStats": ("regimes", "RegimeStats"),
    "RegimeAnalysisResult": ("regimes", "RegimeAnalysisResult"),
    "SweepRobustnessResult": ("regimes", "SweepRobustnessResult"),
    "load_regime_config": ("regimes", "load_regime_config"),
    "detect_regimes": ("regimes", "detect_regimes"),
    "get_regime_distribution": ("regimes", "get_regime_distribution"),
    "analyze_regimes_from_equity": ("regimes", "analyze_regimes_from_equity"),
    "analyze_experiment_regimes": ("regimes", "analyze_experiment_regimes"),
    "compute_sweep_robustness": ("regimes", "compute_sweep_robustness"),
    "format_regime_stats_table": ("regimes", "format_regime_stats_table"),
    "create_regime_summary_df": ("regimes", "create_regime_summary_df"),
}

__all__ = list(_EXPORTS)


def __getattr__(name: str):
    if name not in _EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module, attribute = _EXPORTS[name]
    value = getattr(import_module(f".{module}", __name__), attribute)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
