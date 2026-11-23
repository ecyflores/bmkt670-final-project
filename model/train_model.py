from __future__ import annotations

import os
from pathlib import Path

import joblib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import psycopg2
from dotenv import load_dotenv
from sklearn.ensemble import RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error
from sklearn.neighbors import KNeighborsRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FEATURE_TABLE = "ml_features_race_outcome"
FIGURES_DIR = PROJECT_ROOT / "docs" / "figures"
MODEL_PATH = PROJECT_ROOT / "model" / "model.joblib"
GRID_GROUPS = ["0 (verify)", "1-5", "6-10", "11-15", "16+"]
ERROR_METRIC = "MAE"


def main() -> None:
    """Load PostgreSQL data, validate splits, and run training-row exploration.

    Step 1 creates and counts train, validate, and test DataFrames. Step 2
    charts training rows only. Steps 3-7 select the metric and model, evaluate
    it, and interpret its features. Step 8 saves predictions to PostgreSQL and
    saves the chosen model to model/model.joblib for the dashboard.
    """
    load_dotenv(PROJECT_ROOT / ".env")

    required_settings = ("PGDATABASE", "PGUSER", "PGPASSWORD")
    missing_settings = [
        name for name in required_settings if not os.environ.get(name)
    ]
    if missing_settings:
        raise SystemExit(
            "Missing database settings in environment or .env: "
            f"{', '.join(missing_settings)}"
        )

    connection = psycopg2.connect(
        dbname=os.environ["PGDATABASE"],
        user=os.environ["PGUSER"],
        password=os.environ["PGPASSWORD"],
        host=os.getenv("PGHOST", "localhost"),
        port=os.getenv("PGPORT", "5432"),
    )
    try:
        with connection.cursor() as cursor:
            # Step 1: read the ML table and create each split before analysis.
            cursor.execute(
                f"""
                SELECT features.*, results.result_id,
                       w.temperature::double precision   AS weather_temperature,
                       w.humidity::double precision      AS weather_humidity,
                       w.wind_speed::double precision    AS weather_wind_speed,
                       w.precipitation::double precision AS weather_precipitation
                FROM {FEATURE_TABLE} AS features
                LEFT JOIN fact_race_result AS results
                  ON results.race_id = features.race_id
                 AND results.driver_id = features.driver_id
                LEFT JOIN fact_weather AS w
                  ON w.race_id = features.race_id
                """
            )
            columns = [description[0] for description in cursor.description]
            rows = cursor.fetchall()
            df = pd.DataFrame.from_records(rows, columns=columns)

            if "split" not in df.columns:
                raise ValueError(
                    f"The {FEATURE_TABLE} table does not have a 'split' column."
                )
            if df["result_id"].isna().any():
                raise ValueError(
                    "Some ML feature rows do not match a fact_race_result row; "
                    "cannot create prediction foreign keys."
                )

            train = df[df["split"] == "train"]
            validate = df[df["split"] == "validate"]
            test = df[df["split"] == "test"]

            weather_share = df["weather_temperature"].notna().mean() * 100
            print(f"Weather available for {weather_share:.0f}% of rows "
                  "(missing values are filled with the training median).")

            split_counts = {
                "train": len(train),
                "validate": len(validate),
                "test": len(test),
            }
            for split_name, row_count in split_counts.items():
                print(f"{split_name}: {row_count} rows")

            empty_splits = [
                name for name, count in split_counts.items() if count == 0
            ]
            if empty_splits:
                raise ValueError(
                    f"Empty split(s): {', '.join(empty_splits)}. Check the "
                    "season-to-split mapping in etl/transform.py "
                    "(2021-2023 train, 2024 validate, 2025 test), then rerun "
                    "python run_pipeline.py before modeling."
                )

            if train.empty:
                raise ValueError(f"No training rows were returned from {FEATURE_TABLE}.")

            # Step 2: retrieve weather only for races represented in train.
            cursor.execute(
                """
                SELECT race_id, precipitation
                FROM fact_weather
                WHERE race_id = ANY(%s)
                """,
                (train["race_id"].unique().tolist(),),
            )
            precipitation = pd.DataFrame(
                cursor.fetchall(),
                columns=[description[0] for description in cursor.description],
            )
    finally:
        connection.close()

    # Keep post-race weekend weather for descriptive charts, not model inputs.
    training_for_charts = train.merge(precipitation, on="race_id", how="left")
    for column in (
        "target_points",
        "driver_avg_points_last_3_before_race",
        "precipitation",
    ):
        training_for_charts[column] = pd.to_numeric(
            training_for_charts[column], errors="coerce"
        )

    _make_exploration_charts(training_for_charts)

    # Step 3: choose one metric before building models; compare on validate.
    print(
        f"Step 3: Use {ERROR_METRIC} (mean absolute error) on validation rows. "
        "It reports the average prediction error in points."
    )

    # Step 4: use the train mean as every validation row's baseline prediction.
    train_target = train["target_points"]
    validate_target = pd.to_numeric(validate["target_points"], errors="coerce")
    if train_target.isna().any() or validate_target.isna().any():
        raise ValueError(
            "Cannot calculate the baseline MAE because target_points contains "
            "missing or non-numeric values."
        )

    baseline_prediction = train_target.mean()
    baseline_mae = (validate_target - baseline_prediction).abs().mean()
    print(f"Step 4: Training-mean baseline prediction: {baseline_prediction:.2f} points")
    print(f"Step 4: Baseline validation MAE: {baseline_mae:.2f} points")

    # Step 5: fit candidate models on train and compare their validation MAE.
    _train_and_compare_models(train, validate, test, baseline_mae)


def _make_exploration_charts(train: pd.DataFrame) -> None:
    """Save training-only charts of points, grid position, recent form, and rain."""
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)

    target = train["target_points"]
    bins = np.arange(-0.5, np.ceil(target.max()) + 1.5, 1)
    fig, axis = plt.subplots(figsize=(8, 5))
    axis.hist(target, bins=bins, color="#4472C4", edgecolor="white")
    axis.set(
        title="Training target distribution",
        xlabel="Points per driver per race",
        ylabel="Number of driver-race rows",
    )
    fig.tight_layout()
    fig.savefig(FIGURES_DIR / "target_distribution.png", dpi=160)
    plt.close(fig)

    fig, axis = plt.subplots(figsize=(8, 5))
    axis.scatter(
        train["grid_position"],
        target,
        alpha=0.25,
        s=20,
        color="#4472C4",
    )
    axis.set(
        title="Race points vs. starting grid position (training rows)",
        xlabel="Starting grid position (0 retained as recorded)",
        ylabel="Points per driver per race",
    )
    axis.set_xticks(np.arange(0, train["grid_position"].max() + 1, 2))
    fig.tight_layout()
    fig.savefig(FIGURES_DIR / "points_vs_grid_position.png", dpi=160)
    plt.close(fig)

    recent_form = train["driver_avg_points_last_3_before_race"]
    fig, axis = plt.subplots(figsize=(8, 5))
    axis.scatter(recent_form, target, alpha=0.25, s=20, color="#70AD47")
    axis.set(
        title="Race points vs. recent driver form (training rows)",
        xlabel="Average points in driver's last 3 races before this race",
        ylabel="Points per driver per race",
    )
    fig.tight_layout()
    fig.savefig(FIGURES_DIR / "points_vs_recent_form.png", dpi=160)
    plt.close(fig)

    grid_group = pd.cut(
        train["grid_position"],
        bins=[0, 5, 10, 15, np.inf],
        labels=GRID_GROUPS[1:],
    ).astype("object")
    grid_group.loc[train["grid_position"] == 0] = GRID_GROUPS[0]
    train = train.assign(
        grid_group=pd.Categorical(
            grid_group,
            categories=GRID_GROUPS,
            ordered=True,
        ),
        rain_status=np.select(
            [
                train["precipitation"].isna(),
                train["precipitation"].gt(0),
            ],
            ["Unknown", "Rain"],
            default="Dry",
        ),
    )
    mean_points = (
        train.groupby(["grid_group", "rain_status"], observed=False)["target_points"]
        .mean()
        .unstack()
        .reindex(index=GRID_GROUPS)
    )
    rain_status_order = [
        status
        for status in ("Dry", "Rain", "Unknown")
        if train["rain_status"].eq(status).any()
    ]
    mean_points = mean_points.reindex(columns=rain_status_order)
    colors = {"Dry": "#4472C4", "Rain": "#ED7D31", "Unknown": "#A5A5A5"}

    fig, axis = plt.subplots(figsize=(9, 5))
    mean_points.plot(
        kind="bar",
        ax=axis,
        color=[colors[status] for status in rain_status_order],
    )
    axis.set(
        title="Mean race points by starting-grid group and weekend rain",
        xlabel="Starting-grid group",
        ylabel="Mean points per driver-race row",
    )
    axis.tick_params(axis="x", rotation=0)
    axis.legend(title="Weekend precipitation")
    fig.tight_layout()
    fig.savefig(FIGURES_DIR / "points_by_grid_group_and_rain.png", dpi=160)
    plt.close(fig)

    print(
        "Training-only associations: "
        f"grid/points correlation={train['grid_position'].corr(target):.2f}; "
        f"recent-form/points correlation={recent_form.corr(target):.2f}"
    )


def _train_and_compare_models(
    train: pd.DataFrame,
    validate: pd.DataFrame,
    test: pd.DataFrame,
    baseline_mae: float,
) -> None:
    """Train three regressors on train rows and compare validation MAE."""
    excluded_columns = {
        column
        for column in train.columns
        if column == "target_points"
        or column == "split"
        or column.lower().endswith("_id")
    }
    candidate_features = [
        column for column in train.columns if column not in excluded_columns
    ]
    numeric_train_features = train[candidate_features].apply(
        pd.to_numeric,
        errors="coerce",
    )
    # A column is nonnumeric only if a real (non-null) value failed to convert.
    # Plain missing values (e.g. races with no weather record) are fine: the
    # imputer in each pipeline fills them with the training median.
    non_numeric_features = [
        column
        for column in candidate_features
        if (
            train[column].notna() & numeric_train_features[column].isna()
        ).any()
    ]
    if non_numeric_features:
        print(
            "Step 5: Dropping nonnumeric feature columns: "
            + ", ".join(non_numeric_features)
        )

    feature_columns = [
        column
        for column in candidate_features
        if column not in non_numeric_features
    ]
    if not feature_columns:
        raise ValueError("No numeric model features remain after excluding IDs.")

    x_train = numeric_train_features[feature_columns]
    x_validate = validate[feature_columns].apply(pd.to_numeric, errors="coerce")
    y_train = pd.to_numeric(train["target_points"], errors="coerce")
    y_validate = pd.to_numeric(validate["target_points"], errors="coerce")
    if y_train.isna().any() or y_validate.isna().any():
        raise ValueError(
            "Cannot train or score models because target_points contains "
            "missing or non-numeric values."
        )

    models = {
        "Linear regression": Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median")),
                ("model", LinearRegression()),
            ]
        ),
        "KNN (k=5)": Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median")),
                ("scaler", StandardScaler()),
                ("model", KNeighborsRegressor(n_neighbors=5)),
            ]
        ),
        "Random forest": Pipeline(
            [
                ("imputer", SimpleImputer(strategy="median")),
                (
                    "model",
                    RandomForestRegressor(n_estimators=300, random_state=42),
                ),
            ]
        ),
    }

    comparison = [{"Model": "Baseline (train mean)", "Validate MAE": baseline_mae}]
    validation_scores: dict[str, float] = {}
    for model_name, model in models.items():
        model.fit(x_train, y_train)
        predictions = model.predict(x_validate)
        validation_mae = mean_absolute_error(y_validate, predictions)
        validation_scores[model_name] = validation_mae
        comparison.append(
            {
                "Model": model_name,
                "Validate MAE": validation_mae,
            }
        )

    results = pd.DataFrame(comparison)
    print("\nStep 5: Model comparison (lower validation MAE is better)")
    print(results.to_string(index=False, formatters={"Validate MAE": "{:.2f}".format}))

    # Step 6: choose solely by validation MAE, then evaluate test exactly once.
    chosen_model_name = min(validation_scores, key=validation_scores.get)
    chosen_model = models[chosen_model_name]
    x_test = test[feature_columns].apply(pd.to_numeric, errors="coerce")
    y_test = pd.to_numeric(test["target_points"], errors="coerce")
    if y_test.isna().any():
        raise ValueError(
            "Cannot score the chosen model because test target_points contains "
            "missing or non-numeric values."
        )
    test_predictions = chosen_model.predict(x_test)
    test_mae = mean_absolute_error(y_test, test_predictions)
    validate_mae = validation_scores[chosen_model_name]
    print(
        f"\nStep 6: Chosen model: {chosen_model_name} "
        f"(best validation MAE: {validate_mae:.2f} points)"
    )
    print(
        f"Step 6: One-time test MAE: {test_mae:.2f} points "
        f"(validation MAE: {validate_mae:.2f} points)"
    )

    # Step 7: use model-native importance, or regression coefficients for KNN.
    estimator = chosen_model.named_steps["model"]
    if hasattr(estimator, "coef_"):
        importance = pd.Series(
            estimator.coef_,
            index=feature_columns,
            name="Coefficient",
        )
        importance_method = "linear regression coefficients"
    elif hasattr(estimator, "feature_importances_"):
        importance = pd.Series(
            estimator.feature_importances_,
            index=feature_columns,
            name="Importance",
        )
        importance_method = "random forest feature importance"
    else:
        regression = models["Linear regression"].named_steps["model"]
        importance = pd.Series(
            regression.coef_,
            index=feature_columns,
            name="Coefficient",
        )
        importance_method = "linear regression coefficients (KNN has no native importance)"

    top_features = importance.reindex(importance.abs().sort_values(ascending=False).index).head(5)
    print(f"\nStep 7: Top features by {importance_method}")
    for feature_name, feature_value in top_features.items():
        if importance_method.startswith("linear regression"):
            print(f"- {feature_name}: coefficient {feature_value:+.3f}")
        else:
            print(f"- {feature_name}: importance {feature_value:.3f}")

    # Step 8: persist one selected-model prediction for every feature row.
    train_predictions = chosen_model.predict(x_train)
    validate_predictions = chosen_model.predict(x_validate)
    stored_model_name = {
        "Linear regression": "linear_regression",
        "KNN (k=5)": "knn_k5",
        "Random forest": "random_forest",
    }[chosen_model_name]

    # Save the fitted pipeline, its exact feature list, and the test MAE so the
    # dashboard can predict without retraining and stay in sync with training.
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(
        {
            "model": chosen_model,
            "features": feature_columns,
            "test_mae": float(test_mae),
            "model_name": stored_model_name,
        },
        MODEL_PATH,
    )
    print(f"Step 8: Saved {stored_model_name} to {MODEL_PATH}")

    prediction_rows = []
    for split_name, split_frame, actual_values, predicted_values in (
        ("train", train, y_train, train_predictions),
        ("validate", validate, y_validate, validate_predictions),
        ("test", test, y_test, test_predictions),
    ):
        split_predictions = pd.DataFrame(
            {
                "result_id": split_frame["result_id"].to_numpy(),
                "split": split_name,
                "actual": actual_values.to_numpy(dtype=float),
                "predicted": predicted_values,
            }
        )
        split_predictions["error"] = (
            split_predictions["actual"] - split_predictions["predicted"]
        )
        split_predictions["model_name"] = stored_model_name
        prediction_rows.append(split_predictions)

    predictions = pd.concat(prediction_rows, ignore_index=True)
    _save_predictions(predictions)


def _save_predictions(predictions: pd.DataFrame) -> None:
    """Replace the PostgreSQL predictions table with the current model output."""
    rows = [
        (
            int(result_id),
            str(split),
            float(actual),
            float(predicted),
            float(error),
            str(model_name),
        )
        for result_id, split, actual, predicted, error, model_name in predictions[
            [
                "result_id",
                "split",
                "actual",
                "predicted",
                "error",
                "model_name",
            ]
        ].itertuples(index=False, name=None)
    ]
    connection = psycopg2.connect(
        dbname=os.environ["PGDATABASE"],
        user=os.environ["PGUSER"],
        password=os.environ["PGPASSWORD"],
        host=os.getenv("PGHOST", "localhost"),
        port=os.getenv("PGPORT", "5432"),
    )
    try:
        with connection:
            with connection.cursor() as cursor:
                # CASCADE is required because ai_summaries references predictions.
                # It also clears old summaries, which no longer match the new
                # predictions; the last pipeline step regenerates them.
                cursor.execute("TRUNCATE TABLE predictions CASCADE")
                cursor.executemany(
                    """
                    INSERT INTO predictions
                        (result_id, split, actual, predicted, error, model_name)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    rows,
                )
    finally:
        connection.close()

    saved_counts = predictions["split"].value_counts().to_dict()
    print(
        "Step 8: Replaced predictions table with "
        f"{len(predictions)} rows ({saved_counts})."
    )


if __name__ == "__main__":
    main()