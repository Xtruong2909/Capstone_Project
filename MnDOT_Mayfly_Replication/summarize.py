from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).resolve().parent


def save_figure(figure: plt.Figure, name: str) -> None:
    figure.tight_layout()
    figure.savefig(ROOT / "figures" / f"{name}.png", dpi=160)
    plt.close(figure)


def summarize() -> None:
    (ROOT / "figures").mkdir(exist_ok=True)
    test = pd.read_csv(ROOT / "results/test_metrics.csv")
    validation = pd.read_csv(ROOT / "results/validation_metrics.csv")

    for key, label, filename in [
        ("mae", "MAE (vehicles / 5 min)", "mae_comparison"),
        ("rmse", "RMSE (vehicles / 5 min)", "rmse_comparison"),
        ("training_seconds", "Training time (seconds)", "training_time_comparison"),
    ]:
        fig, ax = plt.subplots(figsize=(7, 4))
        for frame, split in ([(test, "Train")] if key == "training_seconds" else [(validation, "Validation"), (test, "Test")]):
            ax.plot(frame.model, frame[key], "o-", label=split)
        ax.set(ylabel=label, xlabel="Random Forest configuration", ylim=(0, None))
        ax.legend()
        save_figure(fig, filename)

    fig, ax = plt.subplots(figsize=(11, 4))
    error_data = []
    for model in test.model:
        suffix = model.removeprefix("RF_")
        frame = pd.read_csv(ROOT / f"results/test_predictions_{suffix}.csv", parse_dates=["forecast_origin"])
        # Choose a fixed interval independently of the observed model errors.
        series = frame.set_index("forecast_origin").loc["2016-04-21 06:00":"2016-04-21 11:59:30"]
        series = series.reindex(pd.date_range("2016-04-21 06:00", "2016-04-21 11:59:30", freq="30s"))
        if not error_data:
            ax.plot(series.index, series.actual, label="Actual", color="black")
        ax.plot(series.index, series.predicted, label=model, alpha=0.8)
        error_data.append(frame.error.abs())
    ax.set(ylabel="Vehicles / 5 min", xlabel="Forecast origin (2016-04-21, local)")
    ax.legend()
    fig.autofmt_xdate()
    save_figure(fig, "actual_vs_predicted")

    fig, ax = plt.subplots(figsize=(7, 4))
    ax.boxplot(error_data, showfliers=False)
    ax.set_xticks(range(1, len(test) + 1), test.model)
    ax.set(ylabel="Absolute error (vehicles / 5 min)", xlabel="Random Forest configuration")
    save_figure(fig, "error_comparison")


if __name__ == "__main__":
    summarize()
