import streamlit as st
import pandas as pd
import altair as alt
import joblib
from pathlib import Path

MODEL_PATH = Path(__file__).resolve().parents[1] / "model" / "model.joblib"

@st.cache_resource
def load_model_bundle():
    return joblib.load(MODEL_PATH) if MODEL_PATH.exists() else None
st.set_page_config(page_title="F1 Dashboard", page_icon="🏎️", layout="wide")

conn = st.connection("postgresql", type="sql")

# test connection
# df = conn.query("SELECT * FROM dim_driver LIMIT 5", ttl=600)
# st.dataframe(df)
def history_page():
    st.title("How Have Drivers Performed in F1 and How Has the Weather Affected Their Performance?")
    season_totals = conn.query(
        """
        SELECT r.season_year,
            d.driver_id,
            d.full_name AS driver,
            SUM(f.points)::float AS total_points,
            COUNT(*) AS races,
            COUNT(*) FILTER (WHERE f.finishing_position = 1) AS wins,
            COUNT(*) FILTER (WHERE f.finishing_position = 2) AS second_place,
            COUNT(*) FILTER (WHERE f.finishing_position = 3) AS third_place
            FROM fact_race_result f
            JOIN dim_race r ON r.race_id = f.race_id
            JOIN dim_driver d ON d.driver_id = f.driver_id
            GROUP BY r.season_year, d.driver_id, d.full_name
        """,
        ttl=600
    )

    race_results = conn.query(
        """
        SELECT r.season_year,
            r.round,
            r.race_name,
            d.full_name AS driver,
            f.finishing_position,
            f.points::float AS points
        FROM fact_race_result f
        JOIN dim_race r ON r.race_id = f.race_id
        JOIN dim_driver d ON d.driver_id = f.driver_id
        ORDER BY r.season_year DESC, r.race_name, f.finishing_position
        """,
        ttl=600
    )

    # Page 1 What Happened 
    # Filters through Seasons
    seasons = sorted(season_totals['season_year'].unique(), reverse=True)
    season = st.selectbox("Season", seasons)

    season_df = (
        season_totals[season_totals['season_year'] == season].sort_values("total_points", ascending=False)
    )

    # Points at the end of the season
    st.subheader(f"{season} Points by Driver")
    st.bar_chart(season_df, x="driver", y="total_points", sort="total_points")
    st.caption(f"Total Championship points scored by each driver in {season}, ordered from least to most points.")

    # Points race by race
    st.subheader(f"{season} Championship Progression")

    race_df = race_results[race_results['season_year'] == season].sort_values(["round", "finishing_position"]).copy()
    race_df['cumulative_points'] = race_df.groupby("driver")["points"].cumsum()

    chosen = st.multiselect("Drivers to show", season_df['driver'].tolist(), default=season_df['driver'].head(5).tolist())
    progress = race_df[race_df['driver'].isin(chosen)].pivot(index="round", columns="driver", values="cumulative_points").fillna(0)
    st.line_chart(progress)
    st.caption("Cumulative points scored by each driver in the selected season, race by race. The top 5 drivers are shown by default, but you can select any combination of drivers to compare their performance.")

    # How a driver has performed over the years
    st.subheader("Driver Performance Over the Years")
    all_drivers = sorted(season_totals['driver'].unique())
    compare = st.multiselect("Compare drivers across seasons", all_drivers, default=season_df['driver'].head(5).tolist())
    career = (season_totals[season_totals['driver'].isin(compare)]
            .pivot(index="season_year", columns="driver", values="total_points"))
    career.index = career.index.astype(str) # removes comma from years so that it shows as 2024 instead of 2,024
    st.line_chart(career)
    st.caption("Driver performance over the years. Select multiple drivers to compare their championship points across different seasons.")
    st.dataframe(season_totals[season_totals['driver'].isin(compare)].sort_values(["driver", "season_year"])
                [["driver", "season_year", "total_points", "races", "wins", "second_place", "third_place"]], hide_index=True)

    # Weather and Did Not Finish (DNF) Analysis
    dnf_weather = conn.query(
        """
        SELECT r.season_year,
            COALESCE(w.weather_condition, 'Unknown') AS weather_condition,
            COUNT(*) AS entries,
            COUNT(*) FILTER (WHERE f.is_dnf) AS dnfs,
            COUNT(DISTINCT f.race_id) AS races
        FROM fact_race_result f
        JOIN dim_race r ON r.race_id = f.race_id
        LEFT JOIN fact_weather w ON w.race_id = f.race_id
        GROUP BY r.season_year, COALESCE(w.weather_condition, 'Unknown')
        """,
        ttl=600,
    )

    st.subheader("Weather Conditions and DNFs")

    only_season = st.checkbox(f"Only show {season}", value=False)
    weather_df = dnf_weather[dnf_weather["season_year"] == season] if only_season else dnf_weather

    by_weather = (
        weather_df.groupby("weather_condition", as_index=False)[["entries", "dnfs", "races"]].sum()
    )
    by_weather["dnf_rate_pct"] = (by_weather["dnfs"] / by_weather["entries"] * 100).round(1)

    st.bar_chart(by_weather, x="weather_condition", y="dnf_rate_pct", sort="-dnf_rate_pct")
    st.caption(
        "Percentage of driver entries that ended in a DNF under each recorded weather condition "
        "(all seasons unless the box above is ticked)."
    )

    st.dataframe(
        by_weather.sort_values("dnf_rate_pct", ascending=False)
        [["weather_condition", "races", "entries", "dnfs", "dnf_rate_pct"]],
        hide_index=True,
    )

    # Frequent DNF drivers 
    dnf_drivers = conn.query(
        """
        SELECT r.season_year,
            d.driver_id,
            d.full_name AS driver,
            COUNT(*) AS starts,
            COUNT(*) FILTER (WHERE f.is_dnf) AS dnfs
        FROM fact_race_result f
        JOIN dim_race   r ON r.race_id   = f.race_id
        JOIN dim_driver d ON d.driver_id = f.driver_id
        GROUP BY r.season_year, d.driver_id, d.full_name
        """,
        ttl=600,
    )

    st.subheader("Drivers with the most DNFs")

    scope = st.radio("Time period", [f"{season} only", "All seasons"], horizontal=True)
    drv_df = dnf_drivers[dnf_drivers["season_year"] == season] if scope.endswith("only") else dnf_drivers

    by_driver = drv_df.groupby("driver", as_index=False)[["starts", "dnfs"]].sum()
    by_driver["dnf_rate_pct"] = (by_driver["dnfs"] / by_driver["starts"] * 100).round(1)

    metric = st.radio("Rank by", ["Number of DNFs", "DNF rate (%)"], horizontal=True)
    min_starts = st.slider("Minimum starts", 1, 50, 10)

    col = "dnfs" if metric == "Number of DNFs" else "dnf_rate_pct"
    top = (
        by_driver[by_driver["starts"] >= min_starts]
        .sort_values(col, ascending=False)
        .head(10)
    )

    st.bar_chart(top, x="driver", y=col, sort=f"-{col}")
    st.caption(
        "The ten drivers with the most DNFs (or the highest DNF rate) in the chosen period, "
        "limited to drivers with at least the minimum number of starts."
    )

    st.dataframe(
        top[["driver", "starts", "dnfs", "dnf_rate_pct"]],
        hide_index=True,
    )


# Page 2 How good are the predictions
def predictions_page():
    st.title("How well does the model predict points?")

    # Step 1: load only validate/test rows
    preds = conn.query(
        """
        SELECT p.model_name,
               p.split,
               p.actual::float    AS actual,
               p.predicted::float AS predicted,
               r.season_year,
               r.race_name,
               d.full_name AS driver,
               f.grid_position,
               f.finishing_position,
               f.is_dnf,
               m.driver_avg_points_last_3_before_race::float AS last3_avg,
               s.summary
        FROM predictions p
        JOIN fact_race_result f ON f.result_id = p.result_id
        JOIN dim_race   r ON r.race_id   = f.race_id
        JOIN dim_driver d ON d.driver_id = f.driver_id
        JOIN ml_features_race_outcome m
              ON m.race_id = f.race_id AND m.driver_id = f.driver_id
        LEFT JOIN ai_summaries s ON s.result_id = p.result_id
        WHERE p.split IN ('validate', 'test')
        """,
        ttl=600,
    )
    train_mean = conn.query(
        "SELECT AVG(target_points)::float AS m FROM ml_features_race_outcome WHERE split = 'train'",
        ttl=600,
    )["m"].iloc[0]

    # Step 2: choices
    model = st.selectbox("Model", sorted(preds["model_name"].unique()))
    splits = st.multiselect("Rows to evaluate", ["validate", "test"], default=["validate", "test"])
    baseline_choice = st.radio(
        "Baseline to beat",
        ["Training-set average points", "Driver's average over last 3 races"],
        horizontal=True,
    )

    df = preds[(preds["model_name"] == model) & (preds["split"].isin(splits))].copy()
    if df.empty:
        st.warning("No rows for that selection.")
        return

    # Step 3: errors for the model and the baseline 
    df["baseline_pred"] = train_mean if baseline_choice.startswith("Training") else df["last3_avg"]
    df["abs_error"] = (df["predicted"] - df["actual"]).abs()
    df["baseline_abs_error"] = (df["baseline_pred"] - df["actual"]).abs()

    mae = df["abs_error"].mean()
    base_mae = df["baseline_abs_error"].mean()
    improvement = (base_mae - mae) / base_mae * 100

    # Chart 1: predicted vs actual 
    st.subheader("Predicted vs. Actual Points")
    lim = float(max(df["actual"].max(), df["predicted"].max()))
    dots = alt.Chart(df).mark_circle(size=45, opacity=0.5).encode(
        x=alt.X("actual:Q", title="Actual points"),
        y=alt.Y("predicted:Q", title="Predicted points"),
        color=alt.Color("split:N", title="Split"),
        tooltip=["driver", "race_name", "season_year", "actual", "predicted"],
    )
    diagonal = alt.Chart(pd.DataFrame({"x": [0, lim], "y": [0, lim]})).mark_line(
        strokeDash=[5, 5], color="gray"
    ).encode(x="x:Q", y="y:Q")
    st.altair_chart(dots + diagonal)
    st.caption(
        "Each dot is one driver in one race the model did not train on. "
        "Dots close to the dashed line were predicted accurately."
    )

    # Metrics: model vs baseline
    st.subheader("Model vs. Baseline")
    c1, c2, c3 = st.columns(3)
    c1.metric("Model MAE (points)", f"{mae:.2f}")
    c2.metric("Baseline MAE (points)", f"{base_mae:.2f}")
    c3.metric("Improvement", f"{improvement:.0f}%")
    if improvement > 0:
        st.success(f"On average, the model misses by {mae:.2f} points, versus {base_mae:.2f} for the baseline.")
    else:
        st.error("The model is not beating the baseline on these rows.")
    st.caption("MAE is the average size of the miss in points. Lower is better.")

    # Table: biggest misses 
    st.subheader("Biggest misses")
    misses = df.sort_values("abs_error", ascending=False).head(10).copy()
    misses["times_mae"] = (misses["abs_error"] / mae).round(1)
    misses["unusual"] = misses["times_mae"].gt(2).map({True: "Yes", False: ""})

    st.dataframe(
        misses[["season_year", "race_name", "driver", "grid_position", "finishing_position",
                "actual", "predicted", "abs_error", "times_mae", "unusual"]].round(2),
        hide_index=True,
        column_config={"season_year": st.column_config.NumberColumn("Season", format="%d")},
    )
    st.caption("The ten largest errors. 'Times MAE' shows how many times bigger each miss is than the model's average miss; above 2 is flagged unusual.")

    w = misses.iloc[0]
    reason = (
        "retired from the race (a DNF), and the model has no feature for crashes or mechanical failures"
        if w["is_dnf"]
        else f"finished P{int(w['finishing_position'])} from P{int(w['grid_position'])} on the grid, and the model only sees grid position and recent form, not race-day pace, strategy, or weather"
    )
    st.write(
        f"**Most unusual miss:** {w['driver']} at the {int(w['season_year'])} {w['race_name']}, "
        f"{w['times_mae']:.1f}× the MAE (predicted {w['predicted']:.1f}, actual {w['actual']:.1f}). "
        f"The driver {reason}."
    )

    st.subheader("AI summaries for test predictions")
    summaries = preds[
        (preds["model_name"] == model)
        & (preds["split"] == "test")
        & preds["summary"].notna()
    ]
    if summaries.empty:
        st.info("No AI summaries are saved yet. Run the pipeline to generate them.")
    else:
        st.dataframe(
            summaries[
                [
                    "season_year",
                    "race_name",
                    "driver",
                    "grid_position",
                    "last3_avg",
                    "predicted",
                    "actual",
                    "summary",
                ]
            ].rename(
                columns={
                    "season_year": "Season",
                    "race_name": "Race",
                    "driver": "Driver",
                    "grid_position": "Grid position",
                    "last3_avg": "Average points in last 3",
                    "predicted": "Predicted points",
                    "actual": "Actual points",
                    "summary": "Summary",
                }
            ).round(
                {
                    "Average points in last 3": 2,
                    "Predicted points": 2,
                    "Actual points": 2,
                }
            ),
            hide_index=True,
            column_config={
                "Summary": st.column_config.TextColumn(width=3000),
            },
            alt="AI-written summaries for held-out test predictions",
        )



# Page 3 What should we do
def recommendations_page():
    st.title("Who should we focus on next?")

    bundle = load_model_bundle()
    if bundle is None:
        st.error("No saved model found. Run model/train_model.py first.")
        return
    model, features, mae = bundle["model"], bundle["features"], bundle["test_mae"]

    # ---------- Prediction tool ----------
    st.subheader("Predict a driver's points before the race")
    c1, c2 = st.columns(2)
    grid_pos = c1.slider("Starting grid position", 1, 20, 5)
    round_no = c1.slider("Round of the season", 1, 24, 10)
    pts_before = c1.number_input("Championship points before the race", 0.0, 700.0, 50.0, step=1.0)
    avg3 = c2.number_input("Average points in the last 3 races", 0.0, 25.0, 8.0, step=0.5)
    starts = c2.number_input("Career starts before this race", 0, 500, 100, step=1)
    season = c2.number_input("Season", 2021, 2035, 2025, step=1)
    month = c2.selectbox("Race month", list(range(1, 13)), index=5)
    sprint = c2.checkbox("Sprint weekend")
    st.markdown("**Race-weekend forecast**")
    w1, w2 = st.columns(2)
    temp = w1.number_input("Temperature (°C)", -10.0, 50.0, 22.0, step=1.0)
    humidity = w1.number_input("Humidity (%)", 0.0, 100.0, 55.0, step=1.0)
    wind = w2.number_input("Wind speed", 0.0, 60.0, 10.0, step=1.0)
    precip = w2.number_input("Precipitation", 0.0, 50.0, 0.0, step=0.5)

    # Same columns, same order, same 0/1 encoding as training.
    row: dict[str, float] = {f: 0 for f in features if f.startswith("race_month_")}
    row.update({
        "season_year": season,
        "round": round_no,
        "grid_position": grid_pos,
        "driver_points_before_race": pts_before,
        "driver_avg_points_last_3_before_race": avg3,
        "driver_starts_before_race": starts,
        "sprint_weekend": int(sprint),
        "weather_temperature": temp,
        "weather_humidity": humidity,
        "weather_wind_speed": wind,
        "weather_precipitation": precip,
    })
    row[f"race_month_{month:02d}"] = 1

    missing = [f for f in features if f not in row]
    if missing:
        st.error(f"The saved model expects inputs this form doesn't collect: {missing}")
        return
    X_new = pd.DataFrame([row])[features]

    pred = max(0.0, float(model.predict(X_new)[0]))   # points can't be negative
    low, high = max(0.0, pred - mae), pred + mae

    m1, m2 = st.columns(2)
    m1.metric("Predicted points", f"{pred:.1f}")
    m2.metric("Likely range", f"{low:.1f} to {high:.1f}")
    st.caption(f"The range is the prediction plus or minus the model's test MAE ({mae:.2f} points).")

    # ---------- Numbers behind the recommendations ----------
    grid = conn.query(
        """
        SELECT CASE WHEN grid_position BETWEEN 1 AND 3  THEN 'Grid 1-3'
                    WHEN grid_position BETWEEN 4 AND 10 THEN 'Grid 4-10'
                    ELSE 'Grid 11+' END AS grid_group,
               AVG(target_points)::float AS avg_points,
               COUNT(*) AS entries
        FROM ml_features_race_outcome
        WHERE grid_position > 0
        GROUP BY 1
        ORDER BY MIN(grid_position)
        """, ttl=600)
    base_mae = conn.query(
        """
        SELECT AVG(ABS(f.target_points - t.m))::float AS base_mae
        FROM ml_features_race_outcome f,
             (SELECT AVG(target_points) AS m
              FROM ml_features_race_outcome WHERE split = 'train') t
        WHERE f.split = 'test'
        """, ttl=600)["base_mae"].iloc[0]
    weather = conn.query(
        """
        SELECT COALESCE(w.weather_condition, 'Unknown') AS weather_condition,
               COUNT(*) AS entries,
               COUNT(*) FILTER (WHERE f.is_dnf) AS dnfs,
               COUNT(DISTINCT f.race_id) AS races
        FROM fact_race_result f
        LEFT JOIN fact_weather w ON w.race_id = f.race_id
        GROUP BY 1
        """, ttl=600)
    tp = conn.query(
        """
        SELECT model_name, actual::float AS actual, predicted::float AS predicted
        FROM predictions WHERE split = 'test'
        """, ttl=600)
    if bundle["model_name"] in set(tp["model_name"]):
        tp = tp[tp["model_name"] == bundle["model_name"]]
    tp = tp.assign(abs_err=(tp["actual"] - tp["predicted"]).abs())

    # ---------- Recommendations ----------
    st.subheader("What the numbers suggest")

    st.bar_chart(grid, x="grid_group", y="avg_points", sort="grid_group")
    st.caption("Average points scored by starting-position group, across all races in the data.")
    top, back = grid.iloc[0]["avg_points"], grid.iloc[-1]["avg_points"]
    st.markdown(
        f"**1. Put effort into qualifying.** Drivers starting 1-3 average **{top:.1f} points**, "
        f"versus **{back:.1f}** from 11th or lower. Prioritize one-lap pace and avoiding grid penalties."
    )

    weather["dnf_rate"] = weather["dnfs"] / weather["entries"] * 100
    overall = weather["dnfs"].sum() / weather["entries"].sum() * 100
    candidates = weather[weather["races"] >= 5]
    if not candidates.empty:
        w = candidates.sort_values("dnf_rate", ascending=False).iloc[0]
        st.markdown(
            f"**2. Plan for {w['weather_condition']} races.** **{w['dnf_rate']:.1f}%** of entries "
            f"ended in a DNF in {w['weather_condition']} conditions ({int(w['races'])} races), "
            f"versus **{overall:.1f}%** overall. Schedule extra reliability checks and a "
            "contingency strategy for those races. This is an association, not proof that the "
            "weather caused the retirements."
        )

    improvement = (base_mae - mae) / base_mae * 100
    st.markdown(
        f"**3. Use the model to compare options, not to set exact targets.** It misses by about "
        f"**{mae:.2f} points** on average, versus **{base_mae:.2f}** for always guessing the "
        f"training average ({improvement:.0f}% better). Use it to rank drivers or compare "
        "grid-slot scenarios."
    )

    # ---------- The limit ----------
    st.subheader("Before you trust the model")
    within = (tp["abs_err"] <= mae).mean() * 100
    worst = tp["abs_err"].max() / mae
    st.warning(
        "The model only sees grid position, points before the race, recent form, career starts, "
        "sprint weekend, round, season, race month, and race-weekend weather. It can't see crashes, mechanical "
        "failures, penalties, tire strategy, or team strength, which cause the biggest "
        f"misses. The model learned from weather that was recorded for each race, when you're predicting a future race enter a forecast."
        f"The forecast errors add uncertainty to the prediction."
        f"The range above is not a guarantee: only **{within:.0f}%** of test results "
        f"landed inside it, and the worst miss was **{worst:.1f}x** the MAE."
    )


pg = st.navigation([
    st.Page(history_page, title="Past Results", icon="📈", default=True, url_path="history"),
    st.Page(predictions_page, title="Model vs. Baseline", icon="🎯", url_path="detailed"),
    st.Page(recommendations_page, title="Recommendations", icon="💡", url_path="recommendations"),
])
pg.run()